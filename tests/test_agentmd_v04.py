"""Comprehensive unit and offline E2E tests for agy-rsi-lab v0.4.0 (`agentmd`)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rsilab import __version__, agentmd_cli
from rsilab.cli_drivers import (
    DRIVER_NAMES,
    ClaudeDriver,
    CodexDriver,
    CustomCommandDriver,
    GeminiDriver,
    OpenCodeDriver,
    detect_drivers,
    get_driver,
)
from rsilab.drivers import (
    AgyDriver,
    Driver,
    DriverOutput,
    MetaRunResult,
    MockDriver,
    TaskRunResult,
    detect_drivers as drivers_detect_drivers,
    get_driver as drivers_get_driver,
)
from rsilab.md_pruner import (
    _fmt_dur_short,
    _fmt_tokens_short,
    build_compile_meta_prompt,
    classify_checklist_tax_verdict,
    export_pack,
    format_audit_terminal,
    format_compile_terminal,
    format_prune_terminal,
    list_packs,
    load_pack,
    parse_markdown_sections,
    reassemble_sections,
    render_audit_markdown,
    render_compile_markdown,
    render_prune_markdown,
    render_unicode_bar,
    run_audit,
    run_compile,
    run_prune,
)
from rsilab.models import HarnessSnapshot
from rsilab.repo_tasks import (
    DEFAULT_SEED_MARKDOWN,
    detect_test_runner,
    init_repo_manifest,
    load_repo_manifest,
    materialize_repo_workspace,
    safe_extract_tar_bytes,
    validate_relative_path,
    verify_repo_manifest,
)


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")


def _hash_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if ".git" in p.parts or "__pycache__" in p.parts:
            continue
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _make_temp_git_repo(base_dir: Path, *, agents_md: str | None = None) -> Path:
    repo = base_dir / "sample_repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test Bot")

    (repo / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    tests_dir = repo / "tests"
    tests_dir.mkdir(exist_ok=True)
    (tests_dir / "test_calc.py").write_text(
        "import unittest\nfrom calc import add\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n",
        encoding="utf-8",
    )
    default_agents = agents_md or (
        "# Sample Repo Instructions\n\n"
        "## Core Invariants\n"
        "- Preserve public API signatures, handle boundary edge cases, and run the test suite to verify changes.\n\n"
        "## Verbose Checklist\n"
        "- Perform an exhaustive mandatory audit and double-check every style guide rule and meeting notes.\n"
        "- Always re-read everything across all directories before finishing.\n\n"
        "## Misc Notes\n"
        "- Keep comments tidy.\n"
    )
    (repo / "AGENTS.md").write_text(default_agents, encoding="utf-8")
    (repo / "CLAUDE.md").write_text("# Peer Claude File\nDo not leak this.\n", encoding="utf-8")
    (repo / ".cursorrules").write_text("peer cursor rules\n", encoding="utf-8")

    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "feat: initial calc module and tests")

    (repo / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n\n"
        "def sub(a: int, b: int) -> int:\n    return a - b\n",
        encoding="utf-8",
    )
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-q", "-m", "feat: add sub helper")
    return repo


def _write_manifest(repo: Path, manifest_path: Path, *, include_heldout: bool = True) -> Path:
    tasks = [
        {
            "id": "tr01_add",
            "title": "Fix add edge case",
            "family": "bugfix",
            "split": "train",
            "prompt": "Ensure add handles integer inputs cleanly.",
            "verify_cmd": [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            "timeout_seconds": 30,
        },
        {
            "id": "tr02_sub",
            "title": "Fix sub edge case",
            "family": "bugfix",
            "split": "train",
            "prompt": "Ensure sub handles integer inputs cleanly.",
            "verify_cmd": [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            "timeout_seconds": 30,
        },
        {
            "id": "tr03_api",
            "title": "Preserve public API",
            "family": "refactor",
            "split": "train",
            "prompt": "Keep calc public API intact.",
            "verify_cmd": [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            "timeout_seconds": 30,
        },
    ]
    if include_heldout:
        tasks.extend(
            [
                {
                    "id": "ho01_sealed_eval",
                    "title": "Heldout check 1",
                    "family": "bugfix",
                    "split": "heldout",
                    "prompt": "Verify heldout invariant 1.",
                    "verify_cmd": [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                    "timeout_seconds": 30,
                },
                {
                    "id": "ho02_sealed_eval",
                    "title": "Heldout check 2",
                    "family": "refactor",
                    "split": "heldout",
                    "prompt": "Verify heldout invariant 2.",
                    "verify_cmd": [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                    "timeout_seconds": 30,
                },
            ]
        )

    payload = {
        "schema_version": "1.0",
        "repo_path": os.path.relpath(repo, manifest_path.parent),
        "base_ref": "HEAD",
        "target_file": "AGENTS.md",
        "tasks": tasks,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return manifest_path


class TestMultiCliDrivers(unittest.TestCase):
    def test_version_and_backward_compat_exports(self) -> None:
        self.assertEqual(__version__, "0.5.1")
        self.assertIs(TaskRunResult, DriverOutput)
        self.assertIs(MetaRunResult, DriverOutput)
        self.assertIsNotNone(Driver)
        self.assertIsNotNone(AgyDriver)
        self.assertIsNotNone(MockDriver)
        self.assertEqual(len(drivers_detect_drivers()), len(DRIVER_NAMES))
        self.assertIsInstance(drivers_get_driver("mock"), MockDriver)

    def test_detect_drivers_structure(self) -> None:
        rows = detect_drivers()
        names = [r["name"] for r in rows]
        self.assertEqual(tuple(names), DRIVER_NAMES)
        by_name = {r["name"]: r for r in rows}
        self.assertTrue(by_name["mock"]["available"])
        self.assertTrue(by_name["custom"]["available"])
        for row in rows:
            self.assertIn("status", row)
            self.assertIn("binary", row)
            self.assertIn("description", row)

    def test_get_driver_registry_all_and_invalid(self) -> None:
        self.assertIsInstance(get_driver("agy"), AgyDriver)
        self.assertIsInstance(get_driver("claude", safe_mode=True, effort="high"), ClaudeDriver)
        self.assertIsInstance(get_driver("codex", effort="medium"), CodexDriver)
        self.assertIsInstance(get_driver("opencode"), OpenCodeDriver)
        self.assertIsInstance(get_driver("gemini"), GeminiDriver)
        self.assertIsInstance(get_driver("custom", driver_cmd="echo hi"), CustomCommandDriver)
        self.assertIsInstance(get_driver("mock"), MockDriver)
        with self.assertRaises(ValueError):
            get_driver("custom")
        with self.assertRaises(ValueError):
            get_driver("unknown_cli")

    def test_claude_driver_command_and_json_parse(self) -> None:
        drv = ClaudeDriver(safe_mode=True, effort="medium")
        cmd = drv.build_command(model="claude-sonnet", mode="auto")
        self.assertEqual(cmd[:6], ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--disable-slash-commands"])
        self.assertIn("--permission-mode", cmd)
        self.assertIn("auto", cmd)
        self.assertIn("--safe-mode", cmd)
        self.assertIn("--model", cmd)
        self.assertIn("--effort", cmd)

        plan_cmd = drv.build_command(model="claude-sonnet", mode="plan")
        self.assertEqual(plan_cmd[plan_cmd.index("--permission-mode") + 1], "plan")

        sample = json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": "OK",
                "num_turns": 2,
                "duration_ms": 1450,
                "total_cost_usd": 0.0125,
                "permission_denials": [],
                "usage": {
                    "input_tokens": 1200,
                    "output_tokens": 150,
                    "cache_read_input_tokens": 800,
                    "cache_creation_input_tokens": 50,
                    "output_tokens_details": {"thinking_tokens": 40},
                },
            }
        )
        out = drv.parse_claude_json(sample, elapsed=1.5, returncode=0)
        self.assertEqual(out.status, "SUCCESS")
        self.assertEqual(out.response, "OK")
        self.assertEqual(out.num_turns, 2)
        self.assertEqual(out.duration_seconds, 1.45)
        self.assertEqual(out.cost_usd, 0.0125)
        self.assertEqual(out.cache_read_tokens, 800)
        self.assertEqual(out.thinking_tokens, 40)
        self.assertEqual(out.total_tokens, 1200 + 150 + 800 + 50)
        self.assertTrue(out.tokens_available)

        err_json = json.dumps(
            {
                "type": "result",
                "is_error": True,
                "terminal_reason": "api_error",
                "api_error_status": 429,
                "result": "Rate limit exceeded",
                "usage": {"input_tokens": 0, "output_tokens": 0},
            }
        )
        err_out = drv.parse_claude_json(err_json, elapsed=0.3, returncode=1)
        self.assertEqual(err_out.status, "DRIVER_ERROR")
        self.assertIn("429", err_out.error_excerpt)

    def test_claude_driver_meta_denied_actions_bounded_retry(self) -> None:
        drv = ClaudeDriver()
        snap = HarnessSnapshot(name="h", harness_dir=".", files={}, content_hash="x")
        denied_payload = json.dumps(
            {
                "type": "result",
                "is_error": False,
                "result": "",
                "num_turns": 1,
                "duration_ms": 500,
                "total_cost_usd": 0.01,
                "permission_denials": [{"tool": "Bash"}],
                "usage": {"input_tokens": 100, "output_tokens": 20},
            }
        )
        ok_payload = json.dumps(
            {
                "type": "result",
                "is_error": False,
                "result": '{"rationale":"ok","markdown":"# Hi"}',
                "num_turns": 1,
                "duration_ms": 700,
                "total_cost_usd": 0.02,
                "permission_denials": [],
                "usage": {"input_tokens": 200, "output_tokens": 30},
            }
        )
        fake_procs = [
            subprocess.CompletedProcess(["claude"], 0, denied_payload, ""),
            subprocess.CompletedProcess(["claude"], 0, ok_payload, ""),
        ]
        with mock.patch("rsilab.cli_drivers.subprocess.run", side_effect=fake_procs) as m_run:
            out = drv.run_meta(Path("."), "optimize", "claude-sonnet", 30, 1, snap)
        self.assertEqual(m_run.call_count, 2)
        self.assertEqual(out.status, "SUCCESS")
        self.assertEqual(out.total_tokens, 350)
        self.assertEqual(out.cost_usd, 0.03)

    def test_claude_driver_safe_mode_default_and_cli_opt_out(self) -> None:
        default_drv = ClaudeDriver()
        self.assertTrue(default_drv.safe_mode)
        self.assertIn("--safe-mode", default_drv.build_command())

        opt_out_drv = ClaudeDriver(safe_mode=False)
        self.assertFalse(opt_out_drv.safe_mode)
        self.assertNotIn("--safe-mode", opt_out_drv.build_command())

        reg_default = get_driver("claude")
        self.assertIsInstance(reg_default, ClaudeDriver)
        self.assertTrue(reg_default.safe_mode)
        self.assertIn("--safe-mode", reg_default.build_command())

        reg_opt_out = get_driver("claude", safe_mode=False)
        self.assertIsInstance(reg_opt_out, ClaudeDriver)
        self.assertFalse(reg_opt_out.safe_mode)
        self.assertNotIn("--safe-mode", reg_opt_out.build_command())

        parser = agentmd_cli.build_parser()
        args_default = parser.parse_args(["audit", "--driver", "claude"])
        self.assertTrue(args_default.safe_mode)
        args_no_safe = parser.parse_args(["audit", "--driver", "claude", "--no-safe-mode"])
        self.assertFalse(args_no_safe.safe_mode)
        args_explicit = parser.parse_args(["prune", "--driver", "claude", "--safe-mode"])
        self.assertTrue(args_explicit.safe_mode)

    def test_codex_driver_command_and_jsonl_parse(self) -> None:
        drv = CodexDriver(effort="low")
        cmd = drv.build_command(Path("/tmp/ws"), model="gpt-5-codex", mode="auto")
        self.assertEqual(cmd[:2], ["codex", "exec"])
        self.assertIn("--json", cmd)
        self.assertIn("--ephemeral", cmd)
        self.assertIn("--skip-git-repo-check", cmd)
        self.assertIn("--ignore-user-config", cmd)
        self.assertIn("--ignore-rules", cmd)
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "workspace-write")
        self.assertEqual(cmd[-1], "-")

        meta_cmd = drv.build_command(Path("/tmp/ws"), mode="plan")
        self.assertEqual(meta_cmd[meta_cmd.index("--sandbox") + 1], "read-only")

        jsonl = "\n".join(
            [
                "non-json preamble banner line",
                json.dumps({"type": "thread.started", "thread_id": "t1"}),
                json.dumps({"type": "item.completed", "item": {"type": "error", "severity": "warning", "message": "ignored warning"}}),
                json.dumps({"type": "turn.started"}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "step 1"}}),
                json.dumps({"type": "turn.completed", "usage": {"input_tokens": 500, "cached_input_tokens": 300, "output_tokens": 50}}),
                json.dumps({"type": "turn.started"}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "FINAL OK"}}),
                json.dumps({"type": "turn.completed", "usage": {"input_tokens": 700, "cached_input_tokens": 400, "output_tokens": 80}}),
            ]
        )
        out = drv.parse_codex_jsonl(jsonl, elapsed=2.1, returncode=0)
        self.assertEqual(out.status, "SUCCESS")
        self.assertEqual(out.response, "FINAL OK")
        self.assertEqual(out.num_turns, 2)
        self.assertEqual(out.input_tokens, 1200)
        self.assertEqual(out.output_tokens, 130)
        self.assertEqual(out.cache_read_tokens, 700)
        self.assertEqual(out.total_tokens, 1330)
        self.assertTrue(out.tokens_available)

        err_jsonl = json.dumps({"type": "turn.failed", "error": {"message": "HTTP 429 rate limit"}})
        err_out = drv.parse_codex_jsonl(err_jsonl, elapsed=0.5, returncode=1)
        self.assertEqual(err_out.status, "DRIVER_ERROR")
        self.assertIn("429", err_out.error_excerpt)

    def test_opencode_driver_command_and_parse(self) -> None:
        drv = OpenCodeDriver()
        cmd = drv.build_command(prompt="hello", model="openai/gpt-5", mode="auto")
        self.assertIn("--auto", cmd)
        self.assertIn("--archived", cmd)
        self.assertEqual(cmd[-1], "hello")

        meta_cmd = drv.build_command(prompt="plan", mode="plan")
        self.assertNotIn("--auto", meta_cmd)

        stream = "\n".join(
            [
                json.dumps({"type": "text", "part": {"text": "Done!"}}),
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "tokens": {"input": 400, "output": 60, "reasoning": 20, "cache": {"read": 100}},
                            "cost": 0.004,
                        },
                    }
                ),
            ]
        )
        out = drv.parse_opencode_output(stream, elapsed=1.2, returncode=0)
        self.assertEqual(out.status, "SUCCESS")
        self.assertEqual(out.response, "Done!")
        self.assertEqual(out.num_turns, 1)
        self.assertEqual(out.total_tokens, 580)
        self.assertEqual(out.cache_read_tokens, 100)
        self.assertEqual(out.cost_usd, 0.004)
        self.assertTrue(out.tokens_available)

        flat = json.dumps({"response": "flat ok", "num_turns": 2, "usage": {"input_tokens": 100, "output_tokens": 25}})
        out_flat = drv.parse_opencode_output(flat, elapsed=0.4, returncode=0)
        self.assertEqual(out_flat.status, "SUCCESS")
        self.assertEqual(out_flat.total_tokens, 125)

        err_out = drv.parse_opencode_output(json.dumps({"type": "error", "error": {"message": "429 too many requests"}}), elapsed=0.2, returncode=1)
        self.assertEqual(err_out.status, "DRIVER_ERROR")
        self.assertIn("429", err_out.error_excerpt)

    def test_codex_driver_missing_binary_and_timeout_status(self) -> None:
        drv = CodexDriver(codex_bin="definitely_missing_codex_binary_xyz")
        snap = HarnessSnapshot(name="h", harness_dir=".", files={}, content_hash="x")
        missing = drv.run_task(Path("."), "hi", "", 10, {}, "t1", snap)
        self.assertEqual(missing.status, "DRIVER_ERROR")
        self.assertEqual(missing.exit_code, 127)
        self.assertFalse(missing.tokens_available)

        timeout_out = drv.parse_codex_jsonl(
            json.dumps({"type": "turn.failed", "error": {"message": "request timed out"}}),
            elapsed=30.0,
            returncode=1,
        )
        self.assertEqual(timeout_out.status, "TIMEOUT")

    def test_gemini_driver_command_parse_and_unavailable(self) -> None:
        drv = GeminiDriver(gemini_bin="definitely_missing_gemini_binary_xyz")
        cmd = drv.build_command(prompt="hi", model="gemini-2.5-pro", mode="auto")
        self.assertIn("--yolo", cmd)
        self.assertIn("--output-format", cmd)
        meta_cmd = drv.build_command(prompt="hi", mode="plan")
        self.assertNotIn("--yolo", meta_cmd)

        payload = json.dumps(
            {
                "response": "OK",
                "stats": {
                    "models": {
                        "gemini-2.5-pro": {
                            "tokens": {"prompt": 300, "candidates": 40, "thoughts": 10, "cached": 120, "total": 350},
                            "api": {"totalRequests": 2, "totalLatencyMs": 1200},
                        }
                    }
                },
            }
        )
        out = drv.parse_gemini_json(payload, elapsed=1.5, returncode=0)
        self.assertEqual(out.status, "SUCCESS")
        self.assertEqual(out.response, "OK")
        self.assertEqual(out.total_tokens, 350)
        self.assertEqual(out.cache_read_tokens, 120)
        self.assertEqual(out.num_turns, 2)
        self.assertEqual(out.duration_seconds, 1.2)
        self.assertTrue(out.tokens_available)

        # Real FileNotFoundError handling when binary is absent
        snap = HarnessSnapshot(name="h", harness_dir=".", files={}, content_hash="x")
        missing = drv.run_task(Path("."), "hi", "", 10, {}, "t1", snap)
        self.assertEqual(missing.status, "DRIVER_ERROR")
        self.assertEqual(missing.exit_code, 127)
        self.assertIn("unavailable", missing.error_excerpt.lower())
        self.assertFalse(missing.tokens_available)

    def test_custom_command_driver_json_and_plain_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "AGENTS.md").write_text("# Test\n", encoding="utf-8")
            snap = HarnessSnapshot(
                name="h",
                harness_dir=".",
                files={"target_markdown": "# Test\n"},
                content_hash="x",
                meta={"mode": "agentmd", "target_file": "AGENTS.md"},
            )

            # 1) Plain stdout -> tokens_available=False, wall-clock duration, placeholders resolved
            script_plain = ws / "plain_runner.py"
            script_plain.write_text(
                "import sys\n"
                "print('args:', sys.argv[1:])\n",
                encoding="utf-8",
            )
            cmd_plain = (
                f"{sys.executable} {script_plain} {{prompt_file}} {{workdir}} {{model}} {{mode}} {{harness_file}}"
            )
            drv_plain = CustomCommandDriver(cmd_plain)
            out_plain = drv_plain.run_task(ws, "hello prompt", "m1", 15, {}, "t1", snap)
            self.assertEqual(out_plain.status, "SUCCESS")
            self.assertFalse(out_plain.tokens_available)
            self.assertEqual(out_plain.total_tokens, 0)
            self.assertIn("m1", out_plain.response)
            self.assertIn("auto", out_plain.response)
            self.assertIn("AGENTS.md", out_plain.response)

            # 2) JSON telemetry stdout -> tokens_available=True
            script_json = ws / "json_runner.py"
            script_json.write_text(
                "import json\n"
                "print(json.dumps({'response': 'ok', 'num_turns': 3, 'usage': {'input_tokens': 210, 'output_tokens': 40, 'total_tokens': 250}}))\n",
                encoding="utf-8",
            )
            drv_json = CustomCommandDriver(f"{sys.executable} {script_json} {{prompt_file}}")
            out_json = drv_json.run_task(ws, "hello", "m1", 15, {}, "t1", snap)
            self.assertEqual(out_json.status, "SUCCESS")
            self.assertTrue(out_json.tokens_available)
            self.assertEqual(out_json.total_tokens, 250)
            self.assertEqual(out_json.num_turns, 3)


class TestMarkdownParser(unittest.TestCase):
    def test_fenced_backticks_and_tildes_roundtrip(self) -> None:
        md = (
            "# Repo Guide\n\n"
            "Intro line.\n\n"
            "## Setup Commands\n"
            "```bash\n"
            "# Not a heading\n"
            "## Also not a heading\n"
            "pytest -q\n"
            "```\n\n"
            "## Verification Rules\n"
            "~~~python\n"
            "## Comment inside tilde fence\n"
            "def f():\n"
            "    return 1\n"
            "~~~\n"
            "- Always verify.\n"
        )
        sections = parse_markdown_sections(md)
        self.assertEqual(len(sections), 3)
        self.assertTrue(sections[0].is_preamble)
        self.assertEqual(sections[0].slug, "s00_preamble")
        self.assertEqual(sections[1].slug, "s01_setup_commands")
        self.assertEqual(sections[2].slug, "s02_verification_rules")
        self.assertIn("## Also not a heading", sections[1].content)
        self.assertIn("## Comment inside tilde fence", sections[2].content)
        self.assertEqual(reassemble_sections(sections), md)

    def test_fallback_h1_h3_and_paragraphs(self) -> None:
        h1_md = "# Alpha\nBody A\n\n# Beta\nBody B\n"
        s1 = parse_markdown_sections(h1_md)
        self.assertEqual(len(s1), 2)
        self.assertEqual(reassemble_sections(s1), h1_md)

        h3_md = "### One\nBody 1\n\n### Two\nBody 2\n"
        s3 = parse_markdown_sections(h3_md)
        self.assertEqual(len(s3), 2)
        self.assertEqual(reassemble_sections(s3), h3_md)

        para_md = "Paragraph one.\n\n```sh\n# block\n\necho hi\n```\n\nParagraph three.\n"
        sp = parse_markdown_sections(para_md)
        self.assertEqual(len(sp), 3)
        self.assertEqual(reassemble_sections(sp), para_md)

    def test_duplicate_headings_produce_unique_slugs(self) -> None:
        md = "## Rules\nA\n\n## Rules\nB\n"
        secs = parse_markdown_sections(md)
        self.assertEqual([s.slug for s in secs], ["s01_rules", "s02_rules"])
        self.assertEqual(reassemble_sections(secs), md)


class TestRepoTasksAndSecurity(unittest.TestCase):
    def test_path_traversal_and_absolute_rejected(self) -> None:
        for bad in ("../AGENTS.md", "/etc/passwd", "a/../../b", "sub\\file.md", "C:/evil.md", "", ".", "a\x00b"):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                validate_relative_path(bad)
        self.assertEqual(validate_relative_path("docs/AGENTS.md").as_posix(), "docs/AGENTS.md")

    def test_manifest_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = root / "bad.json"

            # Shell string verify_cmd rejected
            mpath.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": str(repo),
                        "tasks": [{"id": "t1", "prompt": "p", "verify_cmd": "pytest -q"}],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_repo_manifest(mpath)

            # Duplicate IDs rejected
            mpath.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": str(repo),
                        "tasks": [
                            {"id": "dup", "prompt": "p", "verify_cmd": ["true"]},
                            {"id": "dup", "prompt": "p2", "verify_cmd": ["true"]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_repo_manifest(mpath)

            # Path traversal target_file rejected
            mpath.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": str(repo),
                        "target_file": "../escape.md",
                        "tasks": [{"id": "t1", "prompt": "p", "verify_cmd": ["true"]}],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_repo_manifest(mpath)

    def test_safe_extract_tar_rejects_traversal_and_escaping_symlinks(self) -> None:
        def _build_tar(entries: list[tuple[str, bytes | None, str | None]]) -> bytes:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tf:
                for name, data, sym in entries:
                    ti = tarfile.TarInfo(name=name)
                    if sym is not None:
                        ti.type = tarfile.SYMTYPE
                        ti.linkname = sym
                        tf.addfile(ti)
                    else:
                        payload = data or b""
                        ti.size = len(payload)
                        tf.addfile(ti, io.BytesIO(payload))
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out"
            bad_trav = _build_tar([("../evil.txt", b"x", None)])
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(bad_trav, dest)
            self.assertFalse((Path(td) / "evil.txt").exists())

            bad_abs = _build_tar([("/tmp/evil.txt", b"x", None)])
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(bad_abs, dest)

            bad_sym = _build_tar([("sub/escape_link", None, "../../../etc/passwd")])
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(bad_sym, dest)

            good_tar = _build_tar([("a.txt", b"hello", None), ("link_a", None, "a.txt")])
            safe_extract_tar_bytes(good_tar, dest)
            self.assertEqual((dest / "a.txt").read_text(encoding="utf-8"), "hello")

    def test_safe_extract_tar_rejects_chained_symlink_escape(self) -> None:
        """Chained symlink tar escape (a/s1 -> .., a/s1/s2 -> .., a/s1/s2/pwned.txt) must raise and write nothing outside dest."""
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for name, sym_target in (("a/s1", ".."), ("a/s1/s2", "..")):
                ti = tarfile.TarInfo(name=name)
                ti.type = tarfile.SYMTYPE
                ti.linkname = sym_target
                tf.addfile(ti)
            payload = b"escaped!"
            ti_file = tarfile.TarInfo(name="a/s1/s2/pwned.txt")
            ti_file.size = len(payload)
            tf.addfile(ti_file, io.BytesIO(payload))

        with tempfile.TemporaryDirectory() as td:
            container = Path(td)
            dest = container / "ws"
            sentinel = container / "pwned.txt"
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(buf.getvalue(), dest)
            self.assertFalse(sentinel.exists())

        # Also test direct regular-file write through an existing symlink entry
        buf_overwrite = io.BytesIO()
        with tarfile.open(fileobj=buf_overwrite, mode="w") as tf:
            ti_a = tarfile.TarInfo(name="a.txt")
            ti_a.size = 4
            tf.addfile(ti_a, io.BytesIO(b"orig"))
            ti_sym = tarfile.TarInfo(name="alias.txt")
            ti_sym.type = tarfile.SYMTYPE
            ti_sym.linkname = "a.txt"
            tf.addfile(ti_sym)
            ti_clobber = tarfile.TarInfo(name="alias.txt")
            ti_clobber.size = 3
            tf.addfile(ti_clobber, io.BytesIO(b"bad"))
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "ws"
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(buf_overwrite.getvalue(), dest)
            self.assertEqual((dest / "a.txt").read_text(encoding="utf-8"), "orig")

    def test_git_archive_multi_hop_symlink_escape_rejected(self) -> None:
        """Real git archive containing multi-hop symlink chain escaping dest_root must be rejected."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            deep = repo / "d1" / "d2" / "d3"
            deep.mkdir(parents=True, exist_ok=True)
            os.symlink("../../..", deep / "s1")
            os.symlink("d1/d2/d3/s1/../../..", repo / "escape_link")
            _git(repo, "add", "d1/d2/d3/s1", "escape_link")
            _git(repo, "commit", "-q", "-m", "test: multi-hop symlink chain")

            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            with self.assertRaises(ValueError):
                materialize_repo_workspace(
                    manifest,
                    manifest.tasks[0],
                    root / "extracted_ws",
                    candidate_markdown="# Candidate\n",
                )

    def test_safe_extract_tar_rejects_hardlink_to_or_via_symlink(self) -> None:
        """Hardlinks targeting a symlink or traversing a symlink ancestor must be rejected."""
        # Case 1: hardlink directly targeting a symlink
        buf1 = io.BytesIO()
        with tarfile.open(fileobj=buf1, mode="w") as tf:
            ti_a = tarfile.TarInfo(name="a.txt")
            ti_a.size = 2
            tf.addfile(ti_a, io.BytesIO(b"hi"))
            ti_sym = tarfile.TarInfo(name="sym_a")
            ti_sym.type = tarfile.SYMTYPE
            ti_sym.linkname = "a.txt"
            tf.addfile(ti_sym)
            ti_hl = tarfile.TarInfo(name="hl_to_sym")
            ti_hl.type = tarfile.LNKTYPE
            ti_hl.linkname = "sym_a"
            tf.addfile(ti_hl)

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(buf1.getvalue(), Path(td) / "ws1")

        # Case 2: hardlink whose source traverses a symlink ancestor
        buf2 = io.BytesIO()
        with tarfile.open(fileobj=buf2, mode="w") as tf:
            ti_a = tarfile.TarInfo(name="a.txt")
            ti_a.size = 2
            tf.addfile(ti_a, io.BytesIO(b"hi"))
            ti_sym = tarfile.TarInfo(name="sub/s1")
            ti_sym.type = tarfile.SYMTYPE
            ti_sym.linkname = ".."
            tf.addfile(ti_sym)
            ti_hl = tarfile.TarInfo(name="hl_via_sym")
            ti_hl.type = tarfile.LNKTYPE
            ti_hl.linkname = "sub/s1/a.txt"
            tf.addfile(ti_hl)

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(buf2.getvalue(), Path(td) / "ws2")

    def test_materialize_replaces_intraproject_symlink_target_without_clobbering(self) -> None:
        """Intra-repo symlink AGENTS.md -> README.md must be replaced cleanly without modifying README.md."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            readme_body = "# Original README\nKeep me intact.\n"
            (repo / "README.md").write_text(readme_body, encoding="utf-8")
            (repo / "AGENTS.md").unlink()
            os.symlink("README.md", repo / "AGENTS.md")
            _git(repo, "add", "README.md", "AGENTS.md")
            _git(repo, "commit", "-q", "-m", "chore: symlink AGENTS.md to README.md")

            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            ws = root / "ws"
            materialize_repo_workspace(
                manifest,
                manifest.tasks[0],
                ws,
                candidate_markdown="# Candidate Only\n",
            )
            self.assertFalse((ws / "AGENTS.md").is_symlink())
            self.assertEqual((ws / "AGENTS.md").read_text(encoding="utf-8"), "# Candidate Only\n")
            self.assertEqual((ws / "README.md").read_text(encoding="utf-8"), readme_body)

    def test_cyclic_symlinks_rejected_and_dangling_intra_root_allowed(self) -> None:
        """Cyclic symlinks must raise ValueError in both tar and copytree paths; valid dangling intra-root symlinks pass."""
        def _tar_syms(pairs: list[tuple[str, str]]) -> bytes:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tf:
                for name, target in pairs:
                    ti = tarfile.TarInfo(name=name)
                    ti.type = tarfile.SYMTYPE
                    ti.linkname = target
                    tf.addfile(ti)
            return buf.getvalue()

        # 1) Tar extraction: mutual cycle, self-loop, and indirect cycle all rejected
        for label, pairs in (
            ("mutual", [("a", "b"), ("b", "a")]),
            ("self_loop", [("s1", "s1")]),
            ("indirect", [("a", "b"), ("b", "a"), ("through", "a/missing")]),
        ):
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(ValueError, msg=f"Tar cycle {label} should raise ValueError"):
                    safe_extract_tar_bytes(_tar_syms(pairs), Path(td) / "ws")

        # Valid dangling intra-root symlink in tar is accepted cleanly
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "ws_dangling"
            safe_extract_tar_bytes(_tar_syms([("dangling", "missing_inside.txt")]), dest)
            self.assertTrue((dest / "dangling").is_symlink())
            self.assertEqual(os.readlink(dest / "dangling"), "missing_inside.txt")

        # 2) Non-git copytree fallback: mutual, self-loop, indirect cycles rejected; valid dangling allowed
        for label, pairs in (
            ("mutual", [("a", "b"), ("b", "a")]),
            ("self_loop", [("s1", "s1")]),
            ("indirect", [("a", "b"), ("b", "a"), ("through", "a/missing")]),
        ):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                repo = root / f"plain_{label}"
                repo.mkdir()
                (repo / "AGENTS.md").write_text("# Hi\n", encoding="utf-8")
                for name, target in pairs:
                    os.symlink(target, repo / name)
                mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
                manifest = load_repo_manifest(mpath)
                with self.assertRaises(ValueError, msg=f"Copytree cycle {label} should raise ValueError"):
                    materialize_repo_workspace(
                        manifest,
                        manifest.tasks[0],
                        root / "ws",
                        candidate_markdown="# Cand\n",
                    )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "plain_dangling"
            repo.mkdir()
            (repo / "AGENTS.md").write_text("# Hi\n", encoding="utf-8")
            os.symlink("missing_inside.txt", repo / "dangling")
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            ws = root / "ws_ok"
            materialize_repo_workspace(manifest, manifest.tasks[0], ws, candidate_markdown="# Cand\n")
            self.assertTrue((ws / "dangling").is_symlink())

    def test_tar_regular_file_colliding_with_existing_directory_raises(self) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            ti_dir = tarfile.TarInfo(name="foo")
            ti_dir.type = tarfile.DIRTYPE
            tf.addfile(ti_dir)
            ti_file = tarfile.TarInfo(name="foo")
            ti_file.size = 4
            tf.addfile(ti_file, io.BytesIO(b"data"))
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                safe_extract_tar_bytes(buf.getvalue(), Path(td) / "ws")

    def test_verify_repo_manifest_rejects_escaping_symlink_target_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outside = root / "outside_agents.md"
            outside.write_text("# Outside\n", encoding="utf-8")
            repo = _make_temp_git_repo(root)
            (repo / "AGENTS.md").unlink()
            os.symlink(str(outside), repo / "AGENTS.md")
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            with self.assertRaises(ValueError):
                verify_repo_manifest(mpath, dry_run=True)

    def test_patch_file_cyclic_symlink_rejected_in_dry_run_and_resolve(self) -> None:
        """Cyclic symlink patch_file entries must raise ValueError in load_repo_manifest, dry_run=True, and materialization."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            # 1) Mutual symlink cycle in manifest directory
            os.symlink("p_b.patch", root / "p_a.patch")
            os.symlink("p_a.patch", root / "p_b.patch")
            mpath = root / "tasks_cycle.json"
            mpath.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": str(repo),
                        "base_ref": "HEAD",
                        "target_file": "AGENTS.md",
                        "tasks": [
                            {
                                "id": "t1_cycle",
                                "prompt": "Apply patch",
                                "patch_file": "p_a.patch",
                                "verify_cmd": ["true"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_repo_manifest(mpath)
            with self.assertRaises(ValueError):
                verify_repo_manifest(mpath, dry_run=True)

            # 2) Self-loop symlink inside repo_path
            os.symlink("self_loop.patch", repo / "self_loop.patch")
            mpath2 = root / "tasks_self_cycle.json"
            mpath2.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": str(repo),
                        "base_ref": "HEAD",
                        "target_file": "AGENTS.md",
                        "tasks": [
                            {
                                "id": "t2_cycle",
                                "prompt": "Apply patch",
                                "patch_file": "self_loop.patch",
                                "verify_cmd": ["true"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                verify_repo_manifest(mpath2, dry_run=True)

    def test_copytree_fallback_rejects_escaping_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outside = root / "outside_file.txt"
            outside.write_text("outside-boundary", encoding="utf-8")
            repo = root / "plain_repo"
            repo.mkdir()
            (repo / "AGENTS.md").write_text("# Hi\n", encoding="utf-8")
            os.symlink(str(outside), repo / "bad_link.txt")
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            with self.assertRaises(ValueError):
                materialize_repo_workspace(
                    manifest,
                    manifest.tasks[0],
                    root / "ws",
                    candidate_markdown="# Candidate\n",
                )

    def test_repo_immutability_and_peer_stripping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            before_hashes = _hash_tree(repo)
            mpath = _write_manifest(repo, root / ".agentmd" / "tasks.json")
            manifest = load_repo_manifest(mpath)

            ws = root / "isolated_ws"
            info = materialize_repo_workspace(
                manifest,
                manifest.tasks[0],
                ws,
                candidate_markdown="# Injected Candidate\n",
            )
            self.assertEqual(info["method"], "git_archive")
            self.assertIn("CLAUDE.md", info["stripped_peers"])
            self.assertIn(".cursorrules", info["stripped_peers"])
            self.assertFalse((ws / "CLAUDE.md").exists())
            self.assertFalse((ws / ".cursorrules").exists())
            self.assertEqual((ws / "AGENTS.md").read_text(encoding="utf-8"), "# Injected Candidate\n")

            # Source repo must be completely untouched
            self.assertEqual(_hash_tree(repo), before_hashes)
            self.assertTrue((repo / "CLAUDE.md").is_file())
            self.assertTrue((repo / ".cursorrules").is_file())

    def test_init_repo_manifest_from_git_and_runner_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
            self.assertEqual(detect_test_runner(repo)[0], "pytest")

            go_dir = root / "go_repo"
            go_dir.mkdir()
            (go_dir / "go.mod").write_text("module example\n", encoding="utf-8")
            self.assertEqual(detect_test_runner(go_dir), ("go", ["go", "test", "./..."]))

            rust_dir = root / "rust_repo"
            rust_dir.mkdir()
            (rust_dir / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
            self.assertEqual(detect_test_runner(rust_dir), ("cargo", ["cargo", "test"]))

            js_dir = root / "js_repo"
            js_dir.mkdir()
            (js_dir / "package.json").write_text(json.dumps({"devDependencies": {"vitest": "1.0.0"}}), encoding="utf-8")
            self.assertEqual(detect_test_runner(js_dir)[0], "vitest")

            info = init_repo_manifest(repo, out_path=root / "scaffold.json", from_git=2)
            self.assertEqual(info["num_tasks"], 2)
            self.assertEqual(info["target_file"], "AGENTS.md")
            loaded = load_repo_manifest(Path(info["manifest_path"]))
            self.assertEqual(len(loaded.tasks), 2)
            self.assertIn("TODO:", loaded.tasks[0].prompt)

    def test_verify_repo_manifest_dry_run_and_execute(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)

            dry = verify_repo_manifest(mpath, dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertEqual(dry["num_tasks"], 3)

            full = verify_repo_manifest(mpath, dry_run=False)
            self.assertTrue(full["ok"])
            self.assertTrue(all(t["ok"] for t in full["tasks"]))


class TestAuditPruneCompile(unittest.TestCase):
    def test_audit_verdicts_all_labels(self) -> None:
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": 5.0, "token_delta_pct": 20.0, "duration_delta_pct": 20.0, "regressed_tasks": []})[0],
            "WIN",
        )
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": -5.0, "token_delta_pct": -10.0, "duration_delta_pct": -10.0, "regressed_tasks": ["t1"]})[0],
            "REGRESSION",
        )
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": 0.0, "token_delta_pct": 25.0, "duration_delta_pct": 30.0, "regressed_tasks": []})[0],
            "DOUBLE_TAX",
        )
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": 0.0, "token_delta_pct": 22.0, "duration_delta_pct": 2.0, "regressed_tasks": []})[0],
            "TOKEN_TAX",
        )
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": 0.0, "token_delta_pct": 1.0, "duration_delta_pct": 22.0, "regressed_tasks": []})[0],
            "LATENCY_TAX",
        )
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": 0.0, "token_delta_pct": -20.0, "duration_delta_pct": -18.0, "regressed_tasks": []})[0],
            "WIN",
        )
        self.assertEqual(
            classify_checklist_tax_verdict({"accuracy_delta_pp": 0.0, "token_delta_pct": 2.0, "duration_delta_pct": -1.0, "regressed_tasks": []})[0],
            "NEUTRAL",
        )

    def test_audit_turn_budget_and_repeat_collapse(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            before = _hash_tree(repo)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            out_dir = root / "audit_out"

            report = run_audit(
                manifest=manifest,
                driver=MockDriver(),
                model="",
                out_dir=out_dir,
                repeats=3,
                parallel=2,
                compare_turn_budget=True,
            )
            self.assertTrue((out_dir / "audit_report.json").is_file())
            self.assertTrue((out_dir / "audit_report.md").is_file())
            self.assertIn("turn_budget", report["variants"])
            # Collapses 3 repeats x 3 tasks -> n=3 per-task means (no pseudoreplication)
            self.assertEqual(report["variants"]["current"]["ci"]["accuracy"]["n"], 3)
            self.assertIn("token_ci_width_reduction_pct", report["comparisons"]["turn_budget_vs_current"])
            self.assertLess(report["comparisons"]["turn_budget_vs_current"]["token_delta_pct"], 0.0)
            self.assertEqual(_hash_tree(repo), before)

    def test_audit_tokens_available_false_graceful(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            runner = root / "noop.py"
            runner.write_text("print('plain ok')\n", encoding="utf-8")
            drv = CustomCommandDriver(f"{sys.executable} {runner} {{prompt_file}}")
            out_dir = root / "audit_plain"

            report = run_audit(
                manifest=manifest,
                driver=drv,
                model="",
                out_dir=out_dir,
                repeats=1,
            )
            self.assertFalse(report["tokens_available"])
            self.assertIsNone(report["comparisons"]["current_vs_seed"]["token_delta_pct"])
            self.assertIsNone(report["comparisons"]["current_vs_seed"]["total_tokens"])
            md_text = (out_dir / "audit_report.md").read_text(encoding="utf-8")
            self.assertIn("telemetry unavailable", md_text)

    def test_prune_leave_one_out_and_pinning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            before = _hash_tree(repo)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            def _rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                md = harness.files["target_markdown"].lower()
                has_core = "core invariants" in md
                has_tax = "verbose checklist" in md
                passed = has_core
                toks = 6000 if has_tax else 2500
                dur = 0.25 if has_tax else 0.08
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=dur,
                    num_turns=4,
                    input_tokens=toks,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=toks + 100,
                    simulated_grade={"passed": passed, "assertions_passed": 1 if passed else 0, "assertions_total": 1, "error_cluster": "", "details": ""},
                )

            out_dir = root / "prune_out"
            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_rule),
                model="",
                out_dir=out_dir,
                strategy="leave-one-out",
                keep_sections=["s03_misc_notes"],
                in_place=False,
            )
            by_slug = {s["slug"]: s for s in rep["sections"]}
            self.assertEqual(by_slug["s00_preamble"]["classification"], "KEEP_PINNED")
            self.assertEqual(by_slug["s01_core_invariants"]["classification"], "KEEP_CRITICAL")
            self.assertEqual(by_slug["s02_verbose_checklist"]["classification"], "PRUNE_TAX")
            self.assertEqual(by_slug["s03_misc_notes"]["classification"], "KEEP_PINNED")
            self.assertTrue(rep["confirmation"]["passed"])
            self.assertFalse(rep["interaction_fallback"])
            self.assertFalse(rep["in_place_written"])
            self.assertIn("Core Invariants", rep["pruned_markdown"])
            self.assertNotIn("Verbose Checklist", rep["pruned_markdown"])
            self.assertTrue((out_dir / "pruned.diff").is_file())
            self.assertTrue((out_dir / "prune_report.json").is_file())
            self.assertTrue((out_dir / "prune_report.md").is_file())
            # Source repo untouched when in_place=False
            self.assertEqual(_hash_tree(repo), before)

    def test_prune_single_section_strategy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(),
                model="",
                out_dir=root / "prune_single",
                strategy="single-section",
            )
            self.assertEqual(rep["strategy"], "single-section")
            self.assertTrue(rep["confirmation"]["passed"])
            self.assertLess(rep["final_chars"], rep["original_chars"])

    def test_prune_interaction_greedy_restore_succeeds(self) -> None:
        """Removing Section A alone OR Section B alone passes, but removing BOTH fails -> greedy restore rescues."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = (
                "# Title\n\n"
                "## Guard A\nRule alpha.\n\n"
                "## Guard B\nRule beta.\n\n"
                "## Bloat Tax\nVerbose checklist filler.\n"
            )
            repo = _make_temp_git_repo(root, agents_md=md)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            def _interaction_rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                text = harness.files["target_markdown"]
                has_a = "Rule alpha." in text
                has_b = "Rule beta." in text
                has_bloat = "Verbose checklist filler." in text
                # Disjunctive interaction: passes if AT LEAST ONE of Guard A or Guard B is present!
                passed = has_a or has_b
                toks = 5000 if has_bloat else 2000
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=0.20 if has_bloat else 0.08,
                    num_turns=4,
                    input_tokens=toks,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=toks + 100,
                    simulated_grade={"passed": passed, "assertions_passed": 1 if passed else 0, "assertions_total": 1, "error_cluster": "", "details": ""},
                )

            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_interaction_rule),
                model="",
                out_dir=root / "prune_restore",
                strategy="leave-one-out",
                max_restore=2,
            )
            self.assertFalse(rep["interaction_fallback"])
            self.assertTrue(rep["confirmation"]["passed"])
            self.assertGreaterEqual(len(rep["restore_history"]), 1)
            self.assertNotIn("Verbose checklist filler.", rep["pruned_markdown"])
            self.assertTrue(
                ("Rule alpha." in rep["pruned_markdown"]) or ("Rule beta." in rep["pruned_markdown"])
            )

    def test_prune_interaction_fallback_and_inplace_safety_gate(self) -> None:
        """If confirmation still fails after max_restore=0, fallback to full and REFUSE --in-place overwrite."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = "# Title\n\n## Guard A\nRule alpha.\n\n## Guard B\nRule beta.\n"
            repo = _make_temp_git_repo(root, agents_md=md)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            def _interaction_rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                text = harness.files["target_markdown"]
                passed = ("Rule alpha." in text) or ("Rule beta." in text)
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=0.05,
                    num_turns=3,
                    input_tokens=1000,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=1100,
                    simulated_grade={"passed": passed, "assertions_passed": 1 if passed else 0, "assertions_total": 1, "error_cluster": "", "details": ""},
                )

            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_interaction_rule),
                model="",
                out_dir=root / "prune_fallback",
                strategy="leave-one-out",
                max_restore=0,
                in_place=True,
            )
            self.assertTrue(rep["interaction_fallback"])
            self.assertFalse(rep["confirmation"]["passed"])
            self.assertFalse(rep["in_place_written"])
            self.assertEqual(rep["pruned_markdown"], md)
            self.assertEqual((repo / "AGENTS.md").read_text(encoding="utf-8"), md)

    def test_prune_in_place_writes_only_on_confirmed_zero_regressions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            orig_md = (repo / "AGENTS.md").read_text(encoding="utf-8")
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(),
                model="",
                out_dir=root / "prune_inplace_ok",
                strategy="leave-one-out",
                in_place=True,
            )
            self.assertTrue(rep["confirmation"]["passed"])
            self.assertFalse(rep["interaction_fallback"])
            self.assertTrue(rep["in_place_written"])
            updated = (repo / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(updated, rep["pruned_markdown"])
            self.assertLess(len(updated), len(orig_md))

    def test_prune_keeps_efficiency_section_at_saturated_accuracy(self) -> None:
        """At saturated 100% accuracy, removing an efficiency-driving section that spikes tokens/duration >= 20% classifies it KEEP_EFFICIENCY."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = (
                "# Repo Guide\n\n"
                "## Turn Budget\n"
                "Keep edits batched and stop when green.\n\n"
                "## Sequential Audit Checklist\n"
                "Re-read every file and run full suite three times.\n\n"
                "## Generic Boilerplate\n"
                "Write clean maintainable code.\n"
            )
            repo = _make_temp_git_repo(root, agents_md=md)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            def _sat_rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                text = harness.files["target_markdown"]
                has_tb = "Keep edits batched" in text
                has_tax = "Sequential Audit Checklist" in text
                # Saturated 100% accuracy regardless of sections; Turn Budget cuts tokens & duration strongly,
                # while Sequential Audit Checklist adds a clear tax.
                toks = 4000
                dur = 0.20
                if not has_tb:
                    toks = int(toks * 1.35)
                    dur = round(dur * 1.50, 4)
                if has_tax:
                    toks = int(toks * 1.20)
                    dur = round(dur * 1.20, 4)
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=dur,
                    num_turns=4,
                    input_tokens=toks,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=toks + 100,
                    simulated_grade={
                        "passed": True,
                        "assertions_passed": 1,
                        "assertions_total": 1,
                        "error_cluster": "",
                        "details": "",
                    },
                )

            # Verify CLI flag parsing default & override
            parser = agentmd_cli.build_parser()
            self.assertEqual(parser.parse_args(["prune"]).efficiency_keep_pct, 20.0)
            self.assertEqual(
                parser.parse_args(["prune", "--efficiency-keep-pct", "15"]).efficiency_keep_pct,
                15.0,
            )

            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_sat_rule),
                model="",
                out_dir=root / "prune_eff_keep",
                strategy="leave-one-out",
                efficiency_keep_threshold_pct=20.0,
            )
            by_slug = {s["slug"]: s for s in rep["sections"]}
            self.assertEqual(by_slug["s01_turn_budget"]["classification"], "KEEP_EFFICIENCY")
            self.assertEqual(by_slug["s01_turn_budget"]["final_status"], "kept")
            self.assertEqual(by_slug["s02_sequential_audit_checklist"]["classification"], "PRUNE_TAX")
            self.assertEqual(by_slug["s02_sequential_audit_checklist"]["final_status"], "pruned")
            self.assertEqual(by_slug["s03_generic_boilerplate"]["classification"], "PRUNE_DEAD_WEIGHT")
            self.assertEqual(by_slug["s03_generic_boilerplate"]["final_status"], "pruned")
            self.assertTrue(rep["confirmation"]["passed"])
            self.assertFalse(rep["efficiency_regressed"])
            self.assertFalse(rep["interaction_fallback"])
            self.assertEqual(rep["efficiency_keep_threshold_pct"], 20.0)
            self.assertIn("Keep edits batched", rep["pruned_markdown"])
            self.assertNotIn("Sequential Audit Checklist", rep["pruned_markdown"])
            self.assertNotIn("Generic Boilerplate", rep["pruned_markdown"])

            # Single-section strategy symmetrically classifies efficiency-saving section as KEEP_EFFICIENCY
            rep_single = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_sat_rule),
                model="",
                out_dir=root / "prune_eff_single",
                strategy="single-section",
                efficiency_keep_threshold_pct=20.0,
            )
            by_slug_s = {s["slug"]: s for s in rep_single["sections"]}
            self.assertEqual(by_slug_s["s01_turn_budget"]["classification"], "KEEP_EFFICIENCY")
            self.assertTrue(rep_single["confirmation"]["passed"])

    def test_prune_confirmation_restores_on_efficiency_degradation(self) -> None:
        """If dropping two sections jointly degrades confirmation tokens/duration >= 20%, greedy restore recovers the highest efficiency-saving section and respects max_restore=0 fallback."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = (
                "# Repo Guide\n\n"
                "## Fast Path A\n"
                "Speed rule alpha.\n\n"
                "## Fast Path B\n"
                "Speed rule beta.\n\n"
                "## Bloat Tax\n"
                "Unnecessary verbose checklist.\n"
            )
            repo = _make_temp_git_repo(root, agents_md=md)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            def _joint_eff_rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                text = harness.files["target_markdown"]
                has_a = "Speed rule alpha." in text
                has_b = "Speed rule beta." in text
                has_bloat = "Unnecessary verbose checklist." in text
                # Removing A alone increases duration by +12% (<20%), removing B alone by +4% (<20%),
                # so both are initially dropped as PRUNE_DEAD_WEIGHT. Removing BOTH degrades duration
                # by +45% (>= 20%), triggering efficiency-parity greedy restore of Fast Path A!
                dur = 0.20
                toks = 3000
                if (not has_a) and (not has_b):
                    dur = 0.29
                    toks = 4200
                elif not has_a:
                    dur = 0.224
                    toks = 3300
                elif not has_b:
                    dur = 0.208
                    toks = 3100
                if has_bloat:
                    dur = round(dur * 1.15, 4)
                    toks = int(toks * 1.15)
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=dur,
                    num_turns=4,
                    input_tokens=toks,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=toks + 100,
                    simulated_grade={
                        "passed": True,
                        "assertions_passed": 1,
                        "assertions_total": 1,
                        "error_cluster": "",
                        "details": "",
                    },
                )

            # 1) With max_restore=2: restores Fast Path A (largest individual efficiency loss) and passes!
            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_joint_eff_rule),
                model="",
                out_dir=root / "prune_eff_restore",
                strategy="leave-one-out",
                max_restore=2,
                efficiency_keep_threshold_pct=20.0,
            )
            self.assertTrue(rep["confirmation"]["passed"])
            self.assertFalse(rep["efficiency_regressed"])
            self.assertFalse(rep["interaction_fallback"])
            self.assertEqual(len(rep["restore_history"]), 1)
            self.assertEqual(rep["restore_history"][0]["restored_slug"], "s01_fast_path_a")
            self.assertIn("Speed rule alpha.", rep["pruned_markdown"])
            self.assertNotIn("Unnecessary verbose checklist.", rep["pruned_markdown"])

            # 2) With max_restore=0 and in_place=True: falls back to full and refuses in-place overwrite!
            rep_fb = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_joint_eff_rule),
                model="",
                out_dir=root / "prune_eff_fallback",
                strategy="leave-one-out",
                max_restore=0,
                in_place=True,
                efficiency_keep_threshold_pct=20.0,
            )
            self.assertFalse(rep_fb["confirmation"]["passed"])
            self.assertTrue(rep_fb["efficiency_regressed"])
            self.assertTrue(rep_fb["efficiency_reason"])
            self.assertTrue(rep_fb["interaction_fallback"])
            self.assertFalse(rep_fb["in_place_written"])
            self.assertEqual(rep_fb["pruned_markdown"], md)
            self.assertEqual((repo / "AGENTS.md").read_text(encoding="utf-8"), md)

    def test_compile_heldout_leak_guard(self) -> None:
        heldout_ids = {"ho01_sealed_eval", "ho02_sealed_eval"}
        with self.assertRaises(ValueError):
            build_compile_meta_prompt(
                target_file="AGENTS.md",
                current_markdown="# Clean\n",
                train_feedback={"split": "train", "failed": ["ho01_sealed_eval"]},
                prior_rounds=[],
                known_heldout_ids=heldout_ids,
                round_index=1,
            )
        with self.assertRaises(ValueError):
            build_compile_meta_prompt(
                target_file="AGENTS.md",
                current_markdown="# Clean\n",
                train_feedback={"split": "train"},
                prior_rounds=[{"round_index": 1, "rationale": "saw HO02_SEALED_EVAL"}],
                known_heldout_ids=heldout_ids,
                round_index=2,
            )

    def test_compile_bloat_cap_zero_regression_and_e2e_heldout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            before = _hash_tree(repo)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=True)
            manifest = load_repo_manifest(mpath)

            meta_script = {
                # Round 1: exceeds 6000-char bloat cap -> rejected
                1: {"rationale": "too big", "markdown": "# Big\n" + ("x" * 6200)},
                # Round 2: introduces bad rule -> fails zero-regression veto -> rejected
                2: {"rationale": "regressive", "markdown": "# Bad\nUse skip_tests always.\n"},
                # Round 3: crisp turn-budget markdown -> promoted via Pareto gate!
                3: {
                    "rationale": "concise turn budget",
                    "markdown": (
                        "# Repo Instructions\n\n"
                        "## Core Invariants\n"
                        "- Preserve public API, check boundary edge cases, and verify with tests.\n\n"
                        "## Turn Budget Protocol\n"
                        "- Target 4-6 turns with parallel intake, batched edits, one-shot verification, and stop-when-green.\n"
                    ),
                },
            }
            out_dir = root / "compile_out"
            rep = run_compile(
                manifest=manifest,
                driver=MockDriver(meta_script=meta_script),
                exec_model="",
                meta_model="",
                out_dir=out_dir,
                rounds=3,
                repeats=1,
                parallel=2,
            )
            self.assertEqual(rep["rounds_proposed"], 3)
            self.assertFalse(rep["rounds"][0]["valid"])
            self.assertIn("Bloat cap", rep["rounds"][0]["errors"][0])
            self.assertFalse(rep["rounds"][1]["promoted"])
            self.assertTrue(rep["rounds"][2]["promoted"])
            self.assertIsNotNone(rep["heldout_verification"])
            self.assertEqual(rep["heldout_verification"]["n_tasks"], 2)
            self.assertTrue((out_dir / "compiled.md").is_file())
            self.assertTrue((out_dir / "compiled.diff").is_file())
            self.assertTrue((out_dir / "compile_report.json").is_file())
            self.assertTrue((out_dir / "compile_report.md").is_file())
            self.assertEqual(_hash_tree(repo), before)


class TestPacksAndCli(unittest.TestCase):
    def test_packs_constraints_and_export_guard(self) -> None:
        packs = list_packs()
        names = {p["name"] for p in packs}
        self.assertEqual(names, {"turn-budget-core", "turn-budget-claude", "turn-budget-agents"})
        for p in packs:
            self.assertLess(p["bytes"], 2500, f"Pack {p['name']} exceeds 2.5 KB")
            txt = load_pack(p["name"])
            self.assertIn("4-6", txt)

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "AGENTS.md"
            export_pack("turn-budget-agents", dest)
            self.assertTrue(dest.is_file())
            with self.assertRaises(FileExistsError):
                export_pack("turn-budget-agents", dest, force=False)
            export_pack("turn-budget-core", dest, force=True)
            self.assertIn("Turn-Budget Execution Protocol (Core)", dest.read_text(encoding="utf-8"))

    def test_prune_unknown_keep_section_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            with self.assertRaises(ValueError):
                run_prune(
                    manifest=manifest,
                    driver=MockDriver(),
                    model="",
                    out_dir=root / "prune_err",
                    keep_sections=["s99_nonexistent"],
                )

    def test_agentmd_cli_subcommands_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            tasks_json = root / "tasks.json"
            sink = io.StringIO()

            with contextlib.redirect_stdout(sink):
                self.assertEqual(agentmd_cli.main(["drivers", "--json"]), 0)
                self.assertEqual(agentmd_cli.main(["pack", "--list", "--json"]), 0)
                self.assertEqual(agentmd_cli.main(["pack", "--show", "turn-budget-core"]), 0)
                pack_dest = root / "CLAUDE.pack.md"
                self.assertEqual(
                    agentmd_cli.main(["pack", "--export", "turn-budget-claude", "--out", str(pack_dest)]),
                    0,
                )
                # Overwrite without --force must fail cleanly (exit 1)
                err_sink = io.StringIO()
                with contextlib.redirect_stderr(err_sink):
                    self.assertEqual(
                        agentmd_cli.main(["pack", "--export", "turn-budget-claude", "--out", str(pack_dest)]),
                        1,
                    )
                self.assertEqual(
                    agentmd_cli.main(["pack", "--export", "turn-budget-claude", "--out", str(pack_dest), "--force"]),
                    0,
                )
                self.assertEqual(
                    agentmd_cli.main(["init", "--repo", str(repo), "--out", str(tasks_json), "--from-git", "2"]),
                    0,
                )
                self.assertEqual(agentmd_cli.main(["verify-tasks", "--tasks", str(tasks_json), "--dry-run"]), 0)

                # Write a clean train+heldout manifest for audit/prune/compile CLI checks
                _write_manifest(repo, tasks_json, include_heldout=True)
                self.assertEqual(
                    agentmd_cli.main(
                        [
                            "audit",
                            "--tasks",
                            str(tasks_json),
                            "--driver",
                            "mock",
                            "--compare-turn-budget",
                            "--out",
                            str(root / "cli_audit"),
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    agentmd_cli.main(
                        [
                            "prune",
                            "--tasks",
                            str(tasks_json),
                            "--driver",
                            "mock",
                            "--out",
                            str(root / "cli_prune" / "AGENTS.pruned.md"),
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    agentmd_cli.main(
                        [
                            "compile",
                            "--tasks",
                            str(tasks_json),
                            "--driver",
                            "mock",
                            "--rounds",
                            "2",
                            "--out",
                            str(root / "cli_compile"),
                        ]
                    ),
                    0,
                )


class TestRedesignedReportsAndTerminal(unittest.TestCase):
    def test_unicode_bar_and_compact_formatters_edge_cases(self) -> None:
        # None / missing values gracefully return n/a
        self.assertEqual(render_unicode_bar(None, 100.0), "n/a")
        self.assertEqual(render_unicode_bar(50.0, None), "n/a")
        self.assertEqual(render_unicode_bar(None, None), "n/a")

        # Zero denominators and zero/negative values never raise ZeroDivisionError
        self.assertEqual(render_unicode_bar(0.0, 0.0), "░" * 20)
        self.assertEqual(render_unicode_bar(10.0, 0.0), "░" * 20)
        self.assertEqual(render_unicode_bar(0.0, 100.0), "░" * 20)
        self.assertEqual(render_unicode_bar(-5.0, 100.0), "░" * 20)

        # Scaling and width bounds
        half = render_unicode_bar(50.0, 100.0, width=20)
        self.assertEqual(len(half), 20)
        self.assertEqual(half, "█" * 10 + "░" * 10)
        over = render_unicode_bar(250.0, 100.0, width=20)
        self.assertEqual(len(over), 20)
        self.assertEqual(over, "█" * 20)
        narrow = render_unicode_bar(1.0, 2.0, width=0)
        self.assertEqual(len(narrow), 1)

        # Compact formatters
        self.assertEqual(_fmt_tokens_short(None), "n/a")
        self.assertEqual(_fmt_tokens_short(36683.75), "36.7k")
        self.assertEqual(_fmt_tokens_short(1200000), "1.2M")
        self.assertEqual(_fmt_tokens_short(920), "920")
        self.assertEqual(_fmt_dur_short(None), "n/a")
        self.assertEqual(_fmt_dur_short(31.408), "31.4s")
        self.assertEqual(_fmt_dur_short(0.25), "0.25s")
        self.assertEqual(_fmt_dur_short(0.0), "0.0s")

    def test_redesigned_audit_report_markdown_and_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)
            out_dir = root / "audit_md_test"

            rep = run_audit(
                manifest=manifest,
                driver=MockDriver(),
                model="",
                out_dir=out_dir,
                repeats=1,
                compare_turn_budget=True,
            )
            md = (out_dir / "audit_report.md").read_text(encoding="utf-8")
            self.assertIn("# agentmd Audit Report", md)
            self.assertIn(f"> **Verdict: {rep['verdict']['label']}** —", md)
            self.assertIn("## At-a-Glance Comparison", md)
            self.assertIn("```text", md)
            self.assertIn("Tokens / task (lower is better)", md)
            self.assertIn("Duration / task (lower is better)", md)
            self.assertIn("█", md)
            self.assertIn("## Recommended Next Step", md)
            self.assertIn("agentmd ", md)
            self.assertIn("<details>", md)
            self.assertIn("<summary>Statistical & Per-Task Details</summary>", md)
            self.assertIn("p_holm", md)
            self.assertIn("Cliff's δ", md)
            self.assertIn("tr01_add", md)
            self.assertIn("PASS", md)

            # Standalone render_audit_markdown(report) without raw_results works cleanly
            standalone_md = render_audit_markdown(rep)
            self.assertIn("# agentmd Audit Report", standalone_md)
            self.assertIn("tr01_add", standalone_md)

            # Terminal summary check
            term = format_audit_terminal(rep)
            term_lines = term.splitlines()
            self.assertGreaterEqual(len(term_lines), 6)
            self.assertLessEqual(len(term_lines), 12)
            self.assertIn(f"Verdict: {rep['verdict']['label']}", term)
            self.assertIn("█", term)
            self.assertIn("Pass rate", term)

            # tokens_available=False graceful rendering (Markdown + terminal)
            runner = root / "plain_audit.py"
            runner.write_text("print('ok')\n", encoding="utf-8")
            drv_plain = CustomCommandDriver(f"{sys.executable} {runner} {{prompt_file}}")
            rep_no_tok = run_audit(
                manifest=manifest,
                driver=drv_plain,
                model="",
                out_dir=root / "audit_no_tok",
                repeats=1,
            )
            md_no_tok = (root / "audit_no_tok" / "audit_report.md").read_text(encoding="utf-8")
            self.assertIn("n/a (telemetry unavailable)", md_no_tok)
            term_no_tok = format_audit_terminal(rep_no_tok)
            self.assertIn("n/a (tokens unavailable)", term_no_tok)

    def test_redesigned_prune_report_markdown_fallback_and_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=False)
            manifest = load_repo_manifest(mpath)

            def _rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                md = harness.files["target_markdown"].lower()
                passed = "core invariants" in md
                has_tax = "verbose checklist" in md
                toks = 6000 if has_tax else 2400
                dur = 0.28 if has_tax else 0.10
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=dur,
                    num_turns=4,
                    input_tokens=toks,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=toks + 100,
                    simulated_grade={"passed": passed, "assertions_passed": 1 if passed else 0, "assertions_total": 1, "error_cluster": "", "details": ""},
                )

            out_dir = root / "prune_md_ok"
            rep = run_prune(
                manifest=manifest,
                driver=MockDriver(task_rule=_rule),
                model="",
                out_dir=out_dir,
                strategy="leave-one-out",
            )
            md = (out_dir / "prune_report.md").read_text(encoding="utf-8")
            self.assertIn("# agentmd Prune Report", md)
            self.assertIn("> **Result:", md)
            self.assertIn("0 regressions", md)
            self.assertIn("## Before → After", md)
            self.assertIn("```text", md)
            self.assertIn("█", md)
            self.assertIn("## What Stayed vs. What Got Cut", md)
            self.assertIn("Kept (pinned)", md)
            self.assertIn("Kept (required for accuracy)", md)
            self.assertIn("Cut (slows agent down)", md)
            self.assertIn("Cut (dead weight)", md)
            self.assertIn("`KEEP_CRITICAL`", md)
            self.assertIn("`PRUNE_TAX`", md)
            self.assertIn("`PRUNE_DEAD_WEIGHT`", md)
            self.assertIn("```diff", md)
            self.assertIn("<summary>Confirmation, Greedy-Restore Trace & Raw Metrics</summary>", md)

            term = format_prune_terminal(rep)
            term_lines = term.splitlines()
            self.assertGreaterEqual(len(term_lines), 6)
            self.assertLessEqual(len(term_lines), 12)
            self.assertIn("Result: PASS", term)
            self.assertIn("kept", term)
            self.assertIn("cut", term)
            self.assertIn("█", term)

            # Interaction fallback banner check
            md_fb = "# Title\n\n## Guard A\nRule alpha.\n\n## Guard B\nRule beta.\n"
            repo_fb = _make_temp_git_repo(root / "fb", agents_md=md_fb)
            mpath_fb = _write_manifest(repo_fb, root / "fb_tasks.json", include_heldout=False)
            manifest_fb = load_repo_manifest(mpath_fb)

            def _fb_rule(task_id: str, harness: HarnessSnapshot, ws: Path, env: dict[str, str]) -> DriverOutput:
                text = harness.files["target_markdown"]
                passed = ("Rule alpha." in text) or ("Rule beta." in text)
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=0.08,
                    num_turns=3,
                    input_tokens=1000,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=1100,
                    simulated_grade={"passed": passed, "assertions_passed": 1 if passed else 0, "assertions_total": 1, "error_cluster": "", "details": ""},
                )

            rep_fb = run_prune(
                manifest=manifest_fb,
                driver=MockDriver(task_rule=_fb_rule),
                model="",
                out_dir=root / "prune_md_fb",
                strategy="leave-one-out",
                max_restore=0,
            )
            md_fb_text = render_prune_markdown(rep_fb)
            self.assertIn("FALLBACK_TO_FULL", md_fb_text)
            self.assertIn("reverted to full", md_fb_text)
            self.assertIn("Kept (fallback)", md_fb_text)
            self.assertIn("Result: FALLBACK", format_prune_terminal(rep_fb))

    def test_redesigned_compile_report_markdown_and_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _make_temp_git_repo(root)
            mpath = _write_manifest(repo, root / "tasks.json", include_heldout=True)
            manifest = load_repo_manifest(mpath)
            meta_script = {
                1: {
                    "rationale": "concise turn budget",
                    "markdown": (
                        "# Repo Instructions\n\n"
                        "## Core Invariants\n"
                        "- Preserve public API, check boundary edge cases, and verify with tests.\n\n"
                        "## Turn Budget Protocol\n"
                        "- Target 4-6 turns with parallel intake, batched edits, one-shot verification, and stop-when-green.\n"
                    ),
                }
            }
            out_dir = root / "compile_md_test"
            rep = run_compile(
                manifest=manifest,
                driver=MockDriver(meta_script=meta_script),
                exec_model="",
                meta_model="",
                out_dir=out_dir,
                rounds=1,
                repeats=1,
                parallel=2,
            )
            md = (out_dir / "compile_report.md").read_text(encoding="utf-8")
            self.assertIn("# agentmd Compile Report", md)
            self.assertIn("> **Result:", md)
            self.assertIn("## Before → After", md)
            self.assertIn("```text", md)
            self.assertIn("█", md)
            self.assertIn("## Evolution & Auto-Prune Highlights", md)
            self.assertIn("## Sealed Held-Out Result", md)
            self.assertIn("```diff", md)
            self.assertIn("<summary>Round History & Raw Metrics</summary>", md)

            # Standalone render_compile_markdown reads compiled_diff_path cleanly
            standalone_md = render_compile_markdown(rep)
            self.assertIn("# agentmd Compile Report", standalone_md)
            self.assertIn("```diff", standalone_md)

            term = format_compile_terminal(rep)
            term_lines = term.splitlines()
            self.assertGreaterEqual(len(term_lines), 6)
            self.assertLessEqual(len(term_lines), 12)
            self.assertIn("agentmd compile |", term)
            self.assertIn("Result:", term)
            self.assertIn("█", term)
            self.assertIn("Held-out", term)


if __name__ == "__main__":
    unittest.main()
