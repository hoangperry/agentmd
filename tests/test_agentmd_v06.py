"""Comprehensive unit & offline E2E tests for agentmd v0.6.0 (`fix`, `sync`, CI, wild-corpus engine)."""

from __future__ import annotations

import base64
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from rsilab import __version__
from rsilab.agentmd_cli import main as agentmd_main
from rsilab.fixer import (
    DEFAULT_TURN_BUDGET_SECTION,
    fix_instruction_file,
    fix_markdown_text,
)
from rsilab.linter import (
    _escape_github_message,
    _escape_github_property,
    format_lint_github,
    lint_repository,
    lint_single_content,
    render_lint_output,
    should_fail_lint,
)
from rsilab.syncer import (
    SYNC_TARGETS,
    compute_body_sha256,
    normalize_canonical_body,
    sync_repository,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _tree_sha256(root: Path) -> str:
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != ".git")
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            rel = p.relative_to(root).as_posix()
            h.update(rel.encode("utf-8"))
            if p.is_symlink():
                h.update(b"L" + os.readlink(p).encode("utf-8"))
            else:
                h.update(b"F" + p.read_bytes())
    return h.hexdigest()


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = agentmd_main(argv)
        except SystemExit as exc:
            rc = int(exc.code) if isinstance(exc.code, int) else 0
    return rc, out.getvalue(), err.getvalue()


def _load_audit_module():
    script_path = REPO_ROOT / "scripts" / "audit_wild_corpus.py"
    spec = importlib.util.spec_from_file_location("audit_wild_corpus", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. Version & CLI Help
# ---------------------------------------------------------------------------


class TestVersionAndCliV06(unittest.TestCase):
    def test_version_is_060(self) -> None:
        self.assertEqual(__version__, "0.6.0")
        rc, out, _ = _run_cli(["--version"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "agentmd 0.6.0")

    def test_help_lists_fix_and_sync(self) -> None:
        rc, out, _ = _run_cli(["--help"])
        self.assertEqual(rc, 0)
        self.assertIn("fix", out)
        self.assertIn("sync", out)


# ---------------------------------------------------------------------------
# 2. Auto-Fixer (`fixer.py` & `agentmd fix`)
# ---------------------------------------------------------------------------


class TestFixerEngine(unittest.TestCase):
    def test_amd002_checklist_removal_and_orphaned_heading_cleanup(self) -> None:
        raw = (
            "# Repo Guide\n\n"
            "## Architecture Constraints\n"
            "- Keep `src/app.py` stdlib-only.\n\n"
            "## Pre-Finish Checklist\n"
            "- Read every file in the workspace before making edits.\n"
            "- Double-check everything line by line.\n"
            "- Re-run the full test suite after every edit.\n\n"
            "## Pre-Existing Empty Section\n\n"
            "## Nested Checklist\n"
            "### Sub-Audit\n"
            "- Audit every single line item by item.\n"
        )
        fixed, fixes = fix_markdown_text(raw, rules="AMD002")
        self.assertNotIn("Read every file", fixed)
        self.assertNotIn("Double-check everything", fixed)
        self.assertNotIn("Re-run the full test suite", fixed)
        self.assertNotIn("## Pre-Finish Checklist", fixed)
        self.assertNotIn("## Nested Checklist", fixed)
        self.assertNotIn("### Sub-Audit", fixed)
        # Legitimate architecture section and pre-existing empty heading preserved.
        self.assertIn("## Architecture Constraints", fixed)
        self.assertIn("Keep `src/app.py` stdlib-only.", fixed)
        self.assertIn("## Pre-Existing Empty Section", fixed)
        self.assertTrue(any(f["rule_id"] == "AMD002" for f in fixes))
        # Strict idempotency
        fixed2, _ = fix_markdown_text(fixed, rules="AMD002")
        self.assertEqual(fixed2, fixed)

    def test_amd003_boilerplate_and_blank_line_collapsing_preserves_fences(self) -> None:
        raw = (
            "# Repo Guide\n\n\n\n"
            "- Write clean, maintainable code.\n"
            "- Follow best practices.\n"
            "- Handle all edge cases carefully.\n"
            "- Keep API backwards compatible.\n\n\n\n"
            "```python\n"
            "# Write clean, maintainable code.\n\n\n"
            "# Read every file in the workspace.\n"
            "def f():\n"
            "    return 1\n"
            "```\n\n"
            "~~~\n"
            "Think step by step.\n\n\n"
            "Read every file item by item.\n"
            "~~~\n"
        )
        fixed, fixes = fix_markdown_text(raw, rules="AMD002,AMD003")
        # Boilerplate outside fences removed
        self.assertNotIn("- Write clean, maintainable code.", fixed)
        self.assertNotIn("- Follow best practices.", fixed)
        self.assertNotIn("- Handle all edge cases carefully.", fixed)
        self.assertIn("- Keep API backwards compatible.", fixed)
        # Fenced blocks (``` and ~~~) completely preserved including blank lines inside!
        self.assertIn("# Write clean, maintainable code.\n\n\n# Read every file in the workspace.", fixed)
        self.assertIn("Think step by step.\n\n\nRead every file item by item.", fixed)
        # No triple newlines outside fences
        outside_part = fixed.split("```python")[0]
        self.assertNotIn("\n\n\n", outside_part)
        self.assertTrue(any(f["rule_id"] == "AMD003" for f in fixes))
        fixed2, _ = fix_markdown_text(fixed, rules="AMD002,AMD003")
        self.assertEqual(fixed2, fixed)

    def test_inline_code_spans_preserved_from_amd002_and_amd003(self) -> None:
        raw = (
            "# Linter Rules\n"
            "- Reject prompts that say `read every file` or `write clean, maintainable code`.\n"
            "- Also remove actual checklist tax: read every file before editing.\n"
        )
        fixed, _ = fix_markdown_text(raw, rules="AMD002,AMD003")
        self.assertIn("Reject prompts that say `read every file` or `write clean, maintainable code`.", fixed)
        self.assertNotIn("Also remove actual checklist tax", fixed)
        self.assertEqual(fix_markdown_text(fixed, rules="AMD002,AMD003")[0], fixed)

    def test_amd006_deduplicates_lines_and_headings_preserves_tables_and_fences(self) -> None:
        raw = (
            "# Guide\n\n"
            "## Rules\n"
            "- Run `pytest -q` before PR.\n"
            "-  run `pytest -q`   BEFORE pr.\n\n"
            "## Rules\n"
            "- Keep commits atomic.\n\n"
            "| A | B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n\n"
            "| C | D |\n"
            "| --- | --- |\n"
            "| 3 | 4 |\n\n"
            "```text\n"
            "dup line\n"
            "dup line\n"
            "```\n"
        )
        fixed, fixes = fix_markdown_text(raw, rules="AMD006")
        self.assertEqual(fixed.count("pytest -q"), 1)
        self.assertEqual(fixed.count("## Rules"), 1)
        self.assertIn("- Keep commits atomic.", fixed)
        # Both table separator rows preserved!
        self.assertEqual(fixed.count("| --- | --- |"), 2)
        # Duplicate lines inside code fence preserved!
        self.assertEqual(fixed.count("dup line"), 2)
        self.assertTrue(any(f["rule_id"] == "AMD006" for f in fixes))
        self.assertEqual(fix_markdown_text(fixed, rules="AMD006")[0], fixed)

    def test_amd007_turn_budget_insertion_passes_relint_and_respects_no_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            long_body = "# Project Architecture\n\n" + "\n".join(
                f"- Invariant {i}: keep module {i} strictly deterministic with zero global mutable state."
                for i in range(1, 16)
            ) + "\n"
            (repo / "AGENTS.md").write_text(long_body, encoding="utf-8")

            # Verify DEFAULT_TURN_BUDGET_SECTION <= 420 chars
            self.assertLessEqual(len(DEFAULT_TURN_BUDGET_SECTION), 420)

            res = fix_instruction_file(repo, mode="dry-run")
            self.assertTrue(res["changed"])
            self.assertTrue(res["idempotent"])
            self.assertIn("AMD007", res["fixed_rules"])
            self.assertIn("AMD007", res["before"]["findings_by_rule"])
            self.assertNotIn("AMD007", res["after"]["findings_by_rule"])
            self.assertIn("## Turn Budget", res["diff"])

            # --no-add-turn-budget skips AMD007
            res_no = fix_instruction_file(repo, mode="dry-run", add_turn_budget=False)
            self.assertFalse(res_no["changed"])
            self.assertNotIn("AMD007", res_no["fixed_rules"])
            self.assertIn("AMD007", res_no["after"]["findings_by_rule"])

    def test_stale_paths_and_broken_commands_manual_review_vs_drop_stale_lines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "src").mkdir()
            (repo / "src" / "real.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest"}}), encoding="utf-8"
            )
            content = (
                "# Repo\n"
                "- Edit `src/missing_old.py` when adding routes.\n"
                "- Compare `src/real.py` with `src/also_missing.py`.\n"
                "- Run `npm run ghost-script` before deploy.\n"
                "- Run `npm run test` to verify.\n"
            )
            (repo / "AGENTS.md").write_text(content, encoding="utf-8")

            # Default: AMD004 and AMD005 stay untouched & listed in manual_review_required
            res_default = fix_instruction_file(repo, mode="dry-run")
            self.assertFalse(res_default["changed"])
            mr_rules = {m["rule_id"] for m in res_default["manual_review_required"]}
            self.assertIn("AMD004", mr_rules)
            self.assertIn("AMD005", mr_rules)

            # Explicit opt-in --drop-stale-lines drops standalone stale bullets only
            res_drop = fix_instruction_file(repo, mode="dry-run", drop_stale_lines=True)
            self.assertTrue(res_drop["changed"])
            self.assertTrue(res_drop["idempotent"])
            self.assertIn("AMD004", res_drop["fixed_rules"])
            self.assertIn("AMD005", res_drop["fixed_rules"])
            self.assertIn("-Edit `src/missing_old.py`".replace("-Edit", "- Edit"), res_drop["diff"])
            self.assertIn("- Run `npm run ghost-script`", res_drop["diff"])
            # Multi-path line with real file must NOT be dropped -> stays in manual_review_required!
            self.assertTrue(
                any("src/also_missing.py" in m["message"] for m in res_drop["manual_review_required"])
            )

    def test_dry_run_immutability_out_and_write_modes_via_cli(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            raw = (
                "# Guide\n\n"
                "## Checklist\n"
                "- Read every file in the workspace.\n"
                "- Write clean, maintainable code.\n\n"
                "## Real Rule\n"
                "- Run `python3 -m unittest`.\n"
            )
            agents = repo / "AGENTS.md"
            agents.write_text(raw, encoding="utf-8")
            orig_hash = _tree_sha256(repo)

            # 1. Default dry-run JSON: immutable
            rc, out_json, err = _run_cli(["fix", "--repo", str(repo), "--format", "json"])
            self.assertEqual(rc, 0, err)
            self.assertEqual(_tree_sha256(repo), orig_hash)
            payload = json.loads(out_json)
            for key in (
                "source_file", "mode", "changed", "idempotent", "before", "after",
                "applied_fixes", "manual_review_required", "diff", "wrote_file",
            ):
                self.assertIn(key, payload)
            self.assertEqual(payload["mode"], "dry-run")
            self.assertTrue(payload["changed"])
            self.assertTrue(payload["idempotent"])
            self.assertIsNone(payload["wrote_file"])

            # 2. --out writes separate file, original untouched
            out_file = Path(td) / "fixed_copy.md"
            rc2, out_md, err2 = _run_cli(
                ["fix", "--repo", str(repo), "--out", str(out_file), "--format", "markdown"]
            )
            self.assertEqual(rc2, 0, err2)
            self.assertEqual(agents.read_text(encoding="utf-8"), raw)
            self.assertTrue(out_file.is_file())
            self.assertNotIn("Read every file", out_file.read_text(encoding="utf-8"))
            self.assertIn("## `agentmd fix`", out_md)

            # 3. --write and --out are mutually exclusive (argparse exit 2)
            rc_bad, _, _ = _run_cli(["fix", "--repo", str(repo), "--write", "--out", str(out_file)])
            self.assertEqual(rc_bad, 2)

            # 4. --write atomically updates AGENTS.md and second run is no-op
            rc3, out_txt, err3 = _run_cli(["fix", "--repo", str(repo), "--write"])
            self.assertEqual(rc3, 0, err3)
            self.assertIn("Wrote:  AGENTS.md", out_txt)
            updated = agents.read_text(encoding="utf-8")
            self.assertNotIn("Read every file", updated)
            self.assertNotIn("## Checklist", updated)
            self.assertIn("Run `python3 -m unittest`.", updated)

            rc4, out_j2, _ = _run_cli(["fix", "--repo", str(repo), "--write", "--format", "json"])
            self.assertEqual(rc4, 0)
            p2 = json.loads(out_j2)
            self.assertFalse(p2["changed"])
            self.assertIsNone(p2["wrote_file"])

    def test_fixer_rejects_escaping_and_cyclic_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            outside = base / "outside.md"
            outside.write_text("# Secret\n- Read every file.\n", encoding="utf-8")

            repo = base / "repo"
            repo.mkdir()
            (repo / "AGENTS.md").write_text("# OK\n- Read every file.\n", encoding="utf-8")
            escape_link = repo / "CLAUDE.md"
            os.symlink(outside, escape_link)

            cyc_a = repo / "cyc_a.md"
            cyc_b = repo / "cyc_b.md"
            os.symlink(cyc_b, cyc_a)
            os.symlink(cyc_a, cyc_b)

            intra_link = repo / "GEMINI.md"
            os.symlink(repo / "AGENTS.md", intra_link)

            # Escaping symlink on --file
            with self.assertRaises(ValueError):
                fix_instruction_file(repo, file_path="CLAUDE.md", mode="dry-run")

            # Cyclic symlink on --file
            with self.assertRaises(ValueError):
                fix_instruction_file(repo, file_path="cyc_a.md", mode="dry-run")

            # Symlink target refused on --write (even intra-repo symlink!)
            with self.assertRaises(ValueError):
                fix_instruction_file(repo, file_path="GEMINI.md", mode="write")

            # Symlink destination refused on --out (escaping, intra-repo, cyclic)
            for bad_out in ("CLAUDE.md", "GEMINI.md", "cyc_a.md", "../outside.md"):
                with self.assertRaises(ValueError):
                    fix_instruction_file(repo, file_path="AGENTS.md", mode="out", out_path=bad_out)

            # Escaping external symlink as absolute --out
            ext_link = base / "ext_link.md"
            os.symlink(outside, ext_link)
            with self.assertRaises(ValueError):
                fix_instruction_file(repo, file_path="AGENTS.md", mode="out", out_path=ext_link)


# ---------------------------------------------------------------------------
# 3. Multi-Target Syncer (`syncer.py` & `agentmd sync`)
# ---------------------------------------------------------------------------


class TestSyncerEngine(unittest.TestCase):
    def test_sync_all_four_targets_frontmatter_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            source_text = "# Canonical Rules\n- Use `pytest -q` for tests.   \r\n- Keep patches small.\n\n"
            (repo / "AGENTS.md").write_text(source_text, encoding="utf-8")

            # Dry-run writes nothing
            res_dry = sync_repository(repo, select_all=True, mode="dry-run")
            self.assertFalse(res_dry["in_sync"])
            self.assertTrue(res_dry["any_changed"])
            for rel in SYNC_TARGETS.values():
                self.assertFalse((repo / rel).exists())

            # Write all 4 targets
            res_w = sync_repository(repo, select_all=True, mode="write")
            self.assertTrue(res_w["in_sync"])
            expected_body = normalize_canonical_body(source_text)
            expected_sha = compute_body_sha256(expected_body)
            self.assertEqual(res_w["sha256"], expected_sha)

            for name, rel in SYNC_TARGETS.items():
                p = repo / rel
                self.assertTrue(p.is_file(), f"Missing target {name}: {rel}")
                txt = p.read_text(encoding="utf-8")
                self.assertIn(f"<!-- agentmd:sync:start source=AGENTS.md sha256={expected_sha} -->", txt)
                self.assertIn("<!-- agentmd:sync:end -->", txt)
                self.assertIn("- Use `pytest -q` for tests.", txt)

            # Verify valid YAML frontmatter at line 1 of Cursor .mdc
            mdc = (repo / ".cursor/rules/agentmd.mdc").read_text(encoding="utf-8")
            self.assertTrue(mdc.startswith("---\n"))
            self.assertIn("description:", mdc.split("---\n")[1])
            self.assertIn("alwaysApply: true", mdc.split("---\n")[1])

            # Byte-for-byte idempotent on second write
            snap_before = _tree_sha256(repo)
            res_w2 = sync_repository(repo, select_all=True, mode="write")
            self.assertFalse(res_w2["any_changed"])
            self.assertEqual(_tree_sha256(repo), snap_before)

            # --check exits 0 via CLI
            rc_ok, out_ok, _ = _run_cli(["sync", "--repo", str(repo), "--check", "--all"])
            self.assertEqual(rc_ok, 0)
            self.assertIn("IN SYNC", out_ok)

    def test_sync_preserves_custom_user_notes_above_and_below(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text("# V1\n- Rule A.\n", encoding="utf-8")
            # Pre-existing unmanaged CLAUDE.md and raw .mdc
            (repo / "CLAUDE.md").write_text("# Local Claude Note\nKeep this top note.\n", encoding="utf-8")
            (repo / ".cursor/rules").mkdir(parents=True)
            (repo / ".cursor/rules/agentmd.mdc").write_text(
                "Local Cursor note below.\n", encoding="utf-8"
            )

            sync_repository(repo, targets="claude,cursor", mode="write")
            claude_v1 = (repo / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("# Local Claude Note\nKeep this top note.", claude_v1)
            self.assertIn("# V1\n- Rule A.", claude_v1)

            # Add custom footer note below end marker too
            (repo / "CLAUDE.md").write_text(claude_v1 + "\n## Local Footer\nBottom note.\n", encoding="utf-8")

            mdc_v1 = (repo / ".cursor/rules/agentmd.mdc").read_text(encoding="utf-8")
            self.assertTrue(mdc_v1.startswith("---\n"))
            self.assertIn("Local Cursor note below.", mdc_v1)

            # Update source to V2 and re-sync -> both top and bottom notes preserved!
            (repo / "AGENTS.md").write_text("# V2\n- Rule B.\n", encoding="utf-8")
            sync_repository(repo, targets="claude,cursor", mode="write")
            claude_v2 = (repo / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("# Local Claude Note\nKeep this top note.", claude_v2)
            self.assertIn("## Local Footer\nBottom note.", claude_v2)
            self.assertIn("# V2\n- Rule B.", claude_v2)
            self.assertNotIn("- Rule A.", claude_v2)

            mdc_v2 = (repo / ".cursor/rules/agentmd.mdc").read_text(encoding="utf-8")
            self.assertTrue(mdc_v2.startswith("---\n"))
            self.assertIn("Local Cursor note below.", mdc_v2)
            self.assertIn("# V2\n- Rule B.", mdc_v2)

            # Check passes despite custom notes outside markers!
            rc, _, _ = _run_cli(["sync", "--repo", str(repo), "--check", "--targets", "claude,cursor"])
            self.assertEqual(rc, 0)

    def test_sync_refuses_overwrite_source_and_detects_all_drift_modes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "CLAUDE.md").write_text("# Source in Claude\n- Rule 1.\n", encoding="utf-8")

            # Explicit target matching source must be refused
            with self.assertRaises(ValueError):
                sync_repository(repo, source="CLAUDE.md", targets="claude", mode="write")

            # --all auto-excludes source CLAUDE.md
            res_all = sync_repository(repo, source="CLAUDE.md", select_all=True, mode="write")
            names = [t["target"] for t in res_all["targets"]]
            self.assertEqual(names, ["gemini", "cursor", "copilot"])

            # Check passes
            rc0, _, _ = _run_cli(["sync", "--repo", str(repo), "--source", "CLAUDE.md", "--check", "--all"])
            self.assertEqual(rc0, 0)

            # 1) Tamper inside managed block without touching sha256 header -> exit 1!
            gem = repo / "GEMINI.md"
            gem.write_text(gem.read_text(encoding="utf-8").replace("- Rule 1.", "- TAMPERED."), encoding="utf-8")
            rc1, out1, _ = _run_cli(["sync", "--repo", str(repo), "--source", "CLAUDE.md", "--check", "--targets", "gemini", "--format", "json"])
            self.assertEqual(rc1, 1)
            j1 = json.loads(out1)
            self.assertEqual(j1["targets"][0]["status"], "stale")

            # 2) Malformed / unclosed start marker -> exit 1!
            gem.write_text("<!-- agentmd:sync:start source=CLAUDE.md sha256=abcdef123456 -->\nno end\n", encoding="utf-8")
            rc2, out2, _ = _run_cli(["sync", "--repo", str(repo), "--source", "CLAUDE.md", "--check", "--targets", "gemini", "--format", "json"])
            self.assertEqual(rc2, 1)
            j2 = json.loads(out2)
            self.assertEqual(j2["targets"][0]["status"], "malformed")
            # And --write refuses to corrupt malformed file
            with self.assertRaises(ValueError):
                sync_repository(repo, source="CLAUDE.md", targets="gemini", mode="write")

            # 3) Missing file -> exit 1
            gem.unlink()
            rc3, out3, _ = _run_cli(["sync", "--repo", str(repo), "--source", "CLAUDE.md", "--check", "--targets", "gemini", "--format", "json"])
            self.assertEqual(rc3, 1)
            self.assertEqual(json.loads(out3)["targets"][0]["status"], "missing")

    def test_sync_rejects_escaping_and_cyclic_symlinks_on_source_targets_and_parents(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            outside_dir = base / "outside_dir"
            outside_dir.mkdir()
            outside_file = base / "outside.md"
            outside_file.write_text("# Outside\n", encoding="utf-8")

            repo = base / "repo"
            repo.mkdir()
            (repo / "AGENTS.md").write_text("# Canonical\n- Keep clean.\n", encoding="utf-8")

            # Escaping symlink source
            os.symlink(outside_file, repo / "BAD_SRC.md")
            with self.assertRaises(ValueError):
                sync_repository(repo, source="BAD_SRC.md", targets="gemini", mode="dry-run")

            # Escaping symlink target file
            os.symlink(outside_file, repo / "CLAUDE.md")
            with self.assertRaises(ValueError):
                sync_repository(repo, targets="claude", mode="write")
            (repo / "CLAUDE.md").unlink()

            # Escaping symlink parent dir `.github`
            os.symlink(outside_dir, repo / ".github")
            with self.assertRaises(ValueError):
                sync_repository(repo, targets="copilot", mode="write")
            (repo / ".github").unlink()

            # Escaping symlink intermediate dir `.cursor/rules`
            (repo / ".cursor").mkdir()
            os.symlink(outside_dir, repo / ".cursor" / "rules")
            with self.assertRaises(ValueError):
                sync_repository(repo, targets="cursor", mode="write")
            (repo / ".cursor" / "rules").unlink()

            # Cyclic symlink `.cursor/rules`
            cyc = repo / ".cursor" / "rules"
            os.symlink(cyc, cyc)
            with self.assertRaises(ValueError):
                sync_repository(repo, targets="cursor", mode="check")


# ---------------------------------------------------------------------------
# 4. CI Integration (`--format github` & `.pre-commit-hooks.yaml`)
# ---------------------------------------------------------------------------


class TestCiIntegration(unittest.TestCase):
    def test_github_escaping_and_severity_mapping(self) -> None:
        # Exact escaping order: % first, then \r, \n, :, ,
        self.assertEqual(
            _escape_github_property("100% a:b,c\r\nd"),
            "100%25 a%3Ab%2Cc%0D%0Ad",
        )
        self.assertEqual(
            _escape_github_message("50% line1: ok, yes\r\nline2"),
            "50%25 line1: ok, yes%0D%0Aline2",
        )

        synthetic_report = {
            "findings": [
                {
                    "rule_id": "AMD008",
                    "rule_name": "conflicting-directives",
                    "severity": "error",
                    "file": "AGENTS.md",
                    "line": 4,
                    "message": "100% conflict: npm vs pnpm\nfix it",
                    "suggestion": "Pick one.",
                },
                {
                    "rule_id": "AMD002",
                    "rule_name": "checklist-tax",
                    "severity": "warning",
                    "file": "dir,one/CLAUDE.md",
                    "line": 9,
                    "message": "Exhaustive checklist\r\nseen.",
                    "suggestion": "Trim.",
                },
                {
                    "rule_id": "AMD007",
                    "rule_name": "missing-turn-budget",
                    "severity": "info",
                    "file": "/home/host_leak/should_strip/GEMINI.md",
                    "line": 1,
                    "message": "Missing turn budget.",
                    "suggestion": "Add one.",
                },
            ]
        }
        rendered = render_lint_output(synthetic_report, "github")
        lines = rendered.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(
            lines[0].startswith("::error file=AGENTS.md,line=4,title=AMD008 (conflicting-directives)::")
        )
        self.assertIn("100%25 conflict: npm vs pnpm%0Afix it", lines[0])
        self.assertTrue(
            lines[1].startswith("::warning file=dir%2Cone/CLAUDE.md,line=9,title=AMD002 (checklist-tax)::")
        )
        self.assertIn("Exhaustive checklist%0D%0Aseen.", lines[1])
        self.assertTrue(lines[2].startswith("::notice file="))
        self.assertNotIn("file=/", lines[2])

    def test_lint_cli_format_github_and_fail_on_warn_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Guide\n- Read every file in the workspace.\n",
                encoding="utf-8",
            )
            rc_none, out_gh, _ = _run_cli(["lint", str(repo), "--format", "github", "--fail-on", "none"])
            self.assertEqual(rc_none, 0)
            self.assertIn("::warning file=AGENTS.md,line=2,title=AMD002 (checklist-tax)::", out_gh)
            self.assertNotIn(str(repo), out_gh)
            self.assertNotIn("file=/", out_gh)

            # --fail-on warn alias matches --fail-on warning
            rc_warn, _, _ = _run_cli(["lint", str(repo), "--format", "github", "--fail-on", "warn"])
            rc_warning, _, _ = _run_cli(["lint", str(repo), "--format", "github", "--fail-on", "warning"])
            rc_err, _, _ = _run_cli(["lint", str(repo), "--format", "github", "--fail-on", "error"])
            self.assertEqual(rc_warn, 1)
            self.assertEqual(rc_warning, 1)
            self.assertEqual(rc_err, 0)
            self.assertTrue(should_fail_lint(lint_repository(repo), "warn"))

    def test_pre_commit_hooks_yaml_valid_and_matches_instruction_files(self) -> None:
        hook_file = REPO_ROOT / ".pre-commit-hooks.yaml"
        self.assertTrue(hook_file.is_file())
        raw = hook_file.read_text(encoding="utf-8")

        # Parse top-level hook blocks using stdlib
        blocks = [b.strip() for b in re.split(r"(?m)^(?=- id: )", raw) if b.strip()]
        self.assertEqual(len(blocks), 2)
        parsed_hooks: dict[str, dict[str, str]] = {}
        for block in blocks:
            kv: dict[str, str] = {}
            for line in block.splitlines():
                cleaned = line[2:] if line.startswith("- ") else line.strip()
                if ":" in cleaned:
                    k, v = cleaned.split(":", 1)
                    kv[k.strip()] = v.strip().strip("'\"")
            parsed_hooks[kv["id"]] = kv

        self.assertIn("agentmd-lint", parsed_hooks)
        self.assertIn("agentmd-sync-check", parsed_hooks)
        self.assertEqual(
            parsed_hooks["agentmd-lint"]["entry"],
            "agentmd lint . --fail-on warn --format text",
        )
        self.assertEqual(
            parsed_hooks["agentmd-sync-check"]["entry"],
            "agentmd sync --check --all",
        )
        for hook in parsed_hooks.values():
            self.assertEqual(hook["language"], "python")
            self.assertEqual(hook["pass_filenames"], "false")
            self.assertEqual(hook["always_run"], "false")
            pat = re.compile(hook["files"])
            for should_match in (
                "AGENTS.md",
                "sub/CLAUDE.md",
                "GEMINI.md",
                ".cursorrules",
                ".cursor/rules/agentmd.mdc",
                ".github/copilot-instructions.md",
            ):
                self.assertIsNotNone(pat.search(should_match), f"Regex failed to match {should_match}")
            self.assertIsNone(pat.search("src/main.py"))


# ---------------------------------------------------------------------------
# 5. Wild-Corpus Audit Engine (`scripts/audit_wild_corpus.py`)
# ---------------------------------------------------------------------------


class TestWildCorpusAuditEngine(unittest.TestCase):
    def test_remote_tree_filter_rejects_traversal_and_symlinks(self) -> None:
        mod = _load_audit_module()
        tree = [
            {"path": "AGENTS.md", "mode": "100644", "type": "blob"},
            {"path": "package.json", "mode": "100644", "type": "blob"},
            {"path": ".cursor/rules/style.mdc", "mode": "100644", "type": "blob"},
            {"path": "CLAUDE.md", "mode": "120000", "type": "blob"},  # symlink -> REJECT
            {"path": "../escape/AGENTS.md", "mode": "100644", "type": "blob"},  # traversal -> REJECT
            {"path": "/etc/passwd", "mode": "100644", "type": "blob"},  # absolute -> REJECT
            {"path": "src/app.py", "mode": "100644", "type": "blob"},  # non-instruction -> index only
        ]
        selected, index, rejected = mod.filter_safe_remote_tree_entries(tree)
        selected_posix = [p.as_posix() for p in selected]
        self.assertEqual(selected_posix, [".cursor/rules/style.mdc", "AGENTS.md", "package.json"])
        self.assertIn("src/app.py", index)
        self.assertTrue(any("symlink:CLAUDE.md" in r for r in rejected))
        self.assertTrue(any("traversal:../escape/AGENTS.md" in r for r in rejected))
        self.assertTrue(any("traversal:/etc/passwd" in r for r in rejected))

    def test_linear_quantiles_deterministic(self) -> None:
        mod = _load_audit_module()
        q = mod.compute_quantiles([100, 200, 300, 400, 500])
        self.assertEqual(q["min"], 100.0)
        self.assertEqual(q["p25"], 200.0)
        self.assertEqual(q["median"], 300.0)
        self.assertEqual(q["p75"], 400.0)
        self.assertEqual(q["iqr"], 200.0)
        self.assertEqual(q["p90"], 460.0)
        self.assertEqual(q["max"], 500.0)

    def test_offline_e2e_multi_repo_fixtures_and_immutability(self) -> None:
        mod = _load_audit_module()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            fixtures_root = base / "fixtures"
            fixtures_root.mkdir()

            # Fixture 1: Clean concise repo
            r_clean = fixtures_root / "repo_clean"
            r_clean.mkdir()
            (r_clean / "AGENTS.md").write_text(
                "# Clean Repo\n"
                "## Turn Budget\n"
                "- Aim for 4-6 turns, apply batched edits, and stop immediately when green.\n",
                encoding="utf-8",
            )

            # Fixture 2: Bloated checklist tax + boilerplate + missing turn budget
            r_bloat = fixtures_root / "repo_bloat"
            r_bloat.mkdir()
            bloat_lines = [
                "# Bloated Repo",
                "",
                "## Checklist",
                "- Read every file in the workspace before touching code.",
                "- Audit every line item by item.",
                "- Write clean, maintainable code.",
                "- Follow best practices.",
                "",
                "## Notes",
            ] + [
                f"- Note {i}: keep module {i} strictly compatible with downstream callers."
                for i in range(1, 20)
            ]
            (r_bloat / "AGENTS.md").write_text("\n".join(bloat_lines) + "\n", encoding="utf-8")

            # Fixture 3: Multi-file drift & conflicting package managers (AMD008)
            r_drift = fixtures_root / "repo_drift"
            r_drift.mkdir()
            (r_drift / "AGENTS.md").write_text(
                "# Repo\n- Always use pnpm for installs.\n- Keep diffs small.\n",
                encoding="utf-8",
            )
            (r_drift / "CLAUDE.md").write_text(
                "# Repo\n- Always use npm for installs.\n- Different rule.\n",
                encoding="utf-8",
            )

            # Fixture 4: Empty / no instruction files
            r_empty = fixtures_root / "repo_empty"
            r_empty.mkdir()
            (r_empty / "README.md").write_text("# No agent instructions\n", encoding="utf-8")

            # Fixture 5: Missing directory (tests graceful per-repo error handling)
            missing_path = fixtures_root / "repo_does_not_exist"

            manifest_path = base / "manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "repos": [
                            {"id": "clean", "path": str(r_clean), "category": "python"},
                            {"id": "bloat", "path": str(r_bloat), "category": "web"},
                            {"id": "drift", "path": str(r_drift), "category": "ts"},
                            {"id": "empty", "path": str(r_empty), "category": "misc"},
                            {"id": "missing", "path": str(missing_path), "category": "broken"},
                        ]
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            before_fixtures_sha = _tree_sha256(fixtures_root)
            out_dir = base / "out"

            digest = mod.run_wild_corpus_audit(manifest_path, out_dir=out_dir)

            # Source fixtures must be 100% immutable!
            self.assertEqual(_tree_sha256(fixtures_root), before_fixtures_sha)

            # Verify outputs exist
            digest_file = out_dir / "wild_corpus_digest.json"
            summary_file = out_dir / "wild_corpus_summary.md"
            csv_file = out_dir / "wild_corpus_repos.csv"
            self.assertTrue(digest_file.is_file())
            self.assertTrue(summary_file.is_file())
            self.assertTrue(csv_file.is_file())

            # Verify corpus counts and rates
            self.assertEqual(digest["n_repos_total"], 5)
            self.assertEqual(digest["n_repos_ok"], 4)
            self.assertEqual(digest["n_repos_error"], 1)
            self.assertEqual(digest["n_repos_with_instructions"], 3)
            self.assertEqual(digest["n_files"], 4)
            self.assertEqual(digest["n_multi_file_repos"], 1)
            self.assertEqual(digest["n_peer_drift_repos"], 1)
            self.assertEqual(digest["peer_file_drift_rate"], 100.0)
            self.assertGreater(digest["checklist_tax_rate"], 0.0)
            self.assertGreater(digest["missing_turn_budget_rate"], 0.0)

            # Verify rule prevalence covers AMD001..AMD008
            for i in range(1, 9):
                rid = f"AMD00{i}"
                self.assertIn(rid, digest["rule_prevalence"])
            self.assertEqual(digest["rule_prevalence"]["AMD002"]["repos_count"], 1)
            self.assertEqual(digest["rule_prevalence"]["AMD008"]["repos_count"], 1)

            # Verify quantiles exist with all required keys
            for dist_key in ("file_chars", "file_approx_tokens", "repo_total_chars", "repo_total_approx_tokens"):
                q = digest["quantiles"][dist_key]
                for k in ("min", "p25", "median", "p75", "iqr", "p90", "max"):
                    self.assertIn(k, q)

            # Verify counterfactual fix projection lifts score and resolves findings
            fp = digest["fix_projection"]
            self.assertTrue(fp["all_idempotent"])
            self.assertGreater(fp["after_mean_score"], fp["before_mean_score"])
            self.assertGreater(fp["findings_resolved"], 0)
            self.assertGreaterEqual(fp["n_files_changed"], 1)

            # Verify Markdown summary content
            md_text = summary_file.read_text(encoding="utf-8")
            self.assertIn("Wild-Corpus Instruction Audit Summary", md_text)
            self.assertIn("Rule Prevalence", md_text)
            self.assertIn("Counterfactual `agentmd fix --dry-run`", md_text)

            # Verify CSV rows match manifest count
            with csv_file.open(encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 5)
            by_id = {r["id"]: r for r in rows}
            self.assertEqual(by_id["missing"]["status"], "error")
            self.assertEqual(by_id["drift"]["peer_file_drift"], "True")
            self.assertEqual(by_id["empty"]["has_instructions"], "False")


# ---------------------------------------------------------------------------
# 6. Wave 2 Blind Security & Correctness Regression Suite (B1-B5, P1-P2)
# ---------------------------------------------------------------------------


class TestWave2SecurityAndPolishRegressions(unittest.TestCase):
    def test_b1_validate_out_destination_blocks_repo_alias_and_external_symlink_ancestors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base_real = Path(td).resolve()
            outside = base_real / "outside_dir"
            outside.mkdir()
            repo = base_real / "repo"
            repo.mkdir()
            (repo / "AGENTS.md").write_text(
                "# Clean\n- Read every file in the workspace.\n",
                encoding="utf-8",
            )
            os.symlink(outside, repo / "sym_parent_in_repo")
            os.symlink(outside, base_real / "ext_sym_parent")

            # Case 1a (repo alias via /tmp -> /private/tmp on macOS, or via symlinked prefix):
            if sys.platform == "darwin" and str(base_real).startswith("/private/var/"):
                alias_repo = Path("/" + str(base_real).removeprefix("/private/")) / "repo"
            elif sys.platform == "darwin" and str(base_real).startswith("/private/tmp/"):
                alias_repo = Path("/" + str(base_real).removeprefix("/private/")) / "repo"
            else:
                alias_repo = repo
            with self.assertRaises(ValueError):
                fix_instruction_file(
                    repo.resolve(),
                    file_path="AGENTS.md",
                    mode="out",
                    out_path=str(alias_repo / "sym_parent_in_repo" / "out.md"),
                )

            # Case 1b (explicit macOS /tmp alias when repo is under /private/tmp):
            if sys.platform == "darwin" and Path("/tmp").is_symlink():
                with tempfile.TemporaryDirectory(dir="/tmp") as td_tmp:
                    tmp_base = Path(td_tmp)
                    tmp_out = tmp_base / "outside_dir"
                    tmp_repo = tmp_base / "repo"
                    tmp_out.mkdir()
                    tmp_repo.mkdir()
                    (tmp_repo / "AGENTS.md").write_text("# A\n- Read every file.\n", encoding="utf-8")
                    os.symlink(tmp_out, tmp_repo / "sym_parent_in_repo")
                    with self.assertRaises(ValueError):
                        fix_instruction_file(
                            tmp_repo.resolve(),
                            file_path="AGENTS.md",
                            mode="out",
                            out_path=str(tmp_repo / "sym_parent_in_repo" / "out.md"),
                        )
                    self.assertFalse((tmp_out / "out.md").exists())
                    # Valid non-symlink in-repo path via /tmp alias still succeeds as in-repo write:
                    ok_res = fix_instruction_file(
                        tmp_repo.resolve(),
                        file_path="AGENTS.md",
                        mode="out",
                        out_path=str(tmp_repo / "sub" / "fixed.md"),
                    )
                    self.assertEqual(ok_res["wrote_file"], "sub/fixed.md")
                    self.assertTrue((tmp_repo / "sub" / "fixed.md").is_file())

            # Case 2 (external symlinked parent):
            with self.assertRaises(ValueError):
                fix_instruction_file(
                    repo,
                    file_path="AGENTS.md",
                    mode="out",
                    out_path=str(base_real / "ext_sym_parent" / "out_via_sym.md"),
                )

            # Case 3 (external symlinked grandparent with nonexistent subdir):
            with self.assertRaises(ValueError):
                fix_instruction_file(
                    repo,
                    file_path="AGENTS.md",
                    mode="out",
                    out_path=str(base_real / "ext_sym_parent" / "nested" / "out_nested.md"),
                )

            self.assertFalse((outside / "out.md").exists())
            self.assertFalse((outside / "out_via_sym.md").exists())
            self.assertFalse((outside / "nested" / "out_nested.md").exists())

    def test_b2_audit_wild_corpus_blocks_cache_dir_symlink_escapes_offline_and_fetch(self) -> None:
        mod = _load_audit_module()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            victim_read = base / "victim_outside_cache"
            victim_read.mkdir()
            (victim_read / "AGENTS.md").write_text("# Secret External\n- Keep secret.\n", encoding="utf-8")

            # B2-i: Offline cache `repos/<id>` symlink escape must fail as status="error" (zero external read)
            cache_offline = base / "cache_offline_sym"
            (cache_offline / "repos").mkdir(parents=True)
            os.symlink(victim_read, cache_offline / "repos" / "evil_repo")
            manifest = base / "manifest.json"
            manifest.write_text(
                json.dumps([{"id": "evil_repo", "repo": "acme/evil", "category": "sec"}]),
                encoding="utf-8",
            )
            out_dir = base / "out_offline"
            digest = mod.run_wild_corpus_audit(manifest, out_dir=out_dir, cache_dir=cache_offline)
            self.assertEqual(digest["n_repos_ok"], 0)
            self.assertEqual(digest["n_repos_error"], 1)
            self.assertEqual(digest["repos"][0]["status"], "error")
            self.assertEqual(digest["repos"][0]["n_files"], 0)

            # Prepare mocked gh api payload for fetch tests
            fake_content = base64.b64encode(b"# Fetched\n- Rule.\n").decode("ascii")

            def _fake_gh_api(endpoint: str, *, timeout: int = 30):
                if "/git/trees/" in endpoint:
                    return {"tree": [{"path": "AGENTS.md", "mode": "100644", "type": "blob"}]}
                return {"type": "file", "content": fake_content}

            # B2-ii: Fetch `repos` symlink escape must raise ValueError with zero external writes
            victim_write = base / "victim_write_dir"
            victim_write.mkdir()
            cache_fetch = base / "cache_fetch_sym"
            cache_fetch.mkdir()
            os.symlink(victim_write, cache_fetch / "repos")
            with mock.patch.object(mod, "_gh_api_json", side_effect=_fake_gh_api):
                with self.assertRaises(ValueError):
                    mod.fetch_github_repo_to_cache(
                        {"id": "pwn_repo", "repo": "acme/pwn", "default_branch": "main"},
                        cache_dir=cache_fetch,
                        delay_ms=0,
                    )
            self.assertFalse((victim_write / "pwn_repo").exists())

            # B2-iii: Fetch `_meta` symlink escape must raise ValueError with zero external writes
            victim_meta = base / "victim_meta_dir"
            victim_meta.mkdir()
            cache_meta = base / "cache_meta_sym"
            cache_meta.mkdir()
            os.symlink(victim_meta, cache_meta / "_meta")
            with mock.patch.object(mod, "_gh_api_json", side_effect=_fake_gh_api):
                with self.assertRaises(ValueError):
                    mod.fetch_github_repo_to_cache(
                        {"id": "meta_pwn", "repo": "acme/pwn", "default_branch": "main"},
                        cache_dir=cache_meta,
                        delay_ms=0,
                    )
            self.assertFalse((victim_meta / "meta_pwn.json").exists())

    def test_b3_fix_write_refuses_auto_discovered_intra_repo_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td).resolve()
            (repo / "docs").mkdir()
            real_text = "# Real Doc\n- Read every file in the workspace.\n"
            real_file = repo / "docs" / "REAL.md"
            real_file.write_text(real_text, encoding="utf-8")
            os.symlink(Path("docs/REAL.md"), repo / "AGENTS.md")

            # Auto-discovery (file_path=None) with --write MUST refuse and keep docs/REAL.md untouched!
            with self.assertRaises(ValueError):
                fix_instruction_file(repo, file_path=None, mode="write")
            self.assertEqual(real_file.read_text(encoding="utf-8"), real_text)

            # Same via CLI `agentmd fix --repo <repo> --write`
            rc, _, err = _run_cli(["fix", "--repo", str(repo), "--write"])
            self.assertEqual(rc, 1)
            self.assertIn("symlink", err.lower())
            self.assertEqual(real_file.read_text(encoding="utf-8"), real_text)

    def test_b3_r1_nested_instruction_symlinks_refused_without_mutating_targets(self) -> None:
        raw_content = "# Shared Doc\n- Read every file in the workspace.\n"
        cases = (
            ("packages/app/AGENTS.md", "README.md", Path("../../README.md")),
            ("z/AGENTS.md", "a/REAL.md", Path("../a/REAL.md")),
            ("sub/AGENTS.md", "sub/00_REAL.md", Path("00_REAL.md")),
        )
        for link_rel, target_rel, link_target in cases:
            with self.subTest(link=link_rel, target=target_rel):
                with tempfile.TemporaryDirectory() as td:
                    repo = Path(td).resolve()
                    target_file = repo / target_rel
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    target_file.write_text(raw_content, encoding="utf-8")

                    link_file = repo / link_rel
                    link_file.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(link_target, link_file)

                    with self.assertRaises(ValueError):
                        fix_instruction_file(repo, file_path=None, mode="write")
                    self.assertEqual(target_file.read_text(encoding="utf-8"), raw_content)

    def test_b3_r2_legitimate_nested_file_succeeds_alongside_unrelated_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td).resolve()
            nested = repo / "packages" / "app" / "AGENTS.md"
            nested.parent.mkdir(parents=True, exist_ok=True)
            nested.write_text(
                "# App Guide\n- Read every file in the workspace.\n- Run `pytest -q`.\n",
                encoding="utf-8",
            )
            # Unrelated earlier-sorting symlink pointing at the legitimate nested instruction file
            os.symlink(Path("packages/app/AGENTS.md"), repo / "a_link.md")

            res = fix_instruction_file(repo, file_path=None, mode="write")
            self.assertTrue(res["changed"])
            self.assertEqual(res["wrote_file"], "packages/app/AGENTS.md")
            updated = nested.read_text(encoding="utf-8")
            self.assertNotIn("Read every file", updated)
            self.assertIn("Run `pytest -q`.", updated)

    def test_b3_nested_escaping_and_cyclic_instruction_symlinks_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            outside = base / "outside_secret.md"
            outside.write_text("# Secret\n- Read every file.\n", encoding="utf-8")

            # Nested escaping symlink
            repo_esc = base / "repo_esc"
            (repo_esc / "packages" / "app").mkdir(parents=True)
            os.symlink(outside, repo_esc / "packages" / "app" / "AGENTS.md")
            with self.assertRaises(ValueError):
                fix_instruction_file(repo_esc, file_path=None, mode="write")
            self.assertEqual(outside.read_text(encoding="utf-8"), "# Secret\n- Read every file.\n")

            # Nested cyclic symlink
            repo_cyc = base / "repo_cyc"
            (repo_cyc / "packages" / "app").mkdir(parents=True)
            cyc = repo_cyc / "packages" / "app" / "AGENTS.md"
            os.symlink(cyc, cyc)
            with self.assertRaises(ValueError):
                fix_instruction_file(repo_cyc, file_path=None, mode="write")

    def test_b4_peer_file_drift_false_for_cleanly_synced_repo_and_true_for_tampered_or_divergent(self) -> None:
        mod = _load_audit_module()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()

            # Repo 1: Cleanly synced across all 4 targets via `agentmd sync --write --all`
            r_synced = base / "fx_synced"
            r_synced.mkdir()
            (r_synced / "AGENTS.md").write_text(
                "# Canonical Guide\n"
                "## Turn Budget\n"
                "- Aim for 4-6 turns, batch edits, and stop immediately when green.\n",
                encoding="utf-8",
            )
            sync_repository(r_synced, select_all=True, mode="write")

            # Repo 2: Synced, then managed body tampered without touching header sha256
            r_tampered = base / "fx_tampered"
            r_tampered.mkdir()
            (r_tampered / "AGENTS.md").write_text(
                "# Canonical Guide\n- Keep patches minimal.\n",
                encoding="utf-8",
            )
            sync_repository(r_tampered, targets="claude", mode="write")
            claude_t = r_tampered / "CLAUDE.md"
            claude_t.write_text(
                claude_t.read_text(encoding="utf-8").replace("Keep patches minimal.", "TAMPERED RULE."),
                encoding="utf-8",
            )

            # Repo 3: Genuinely divergent unmanaged peers
            r_div = base / "fx_divergent"
            r_div.mkdir()
            (r_div / "AGENTS.md").write_text("# A\n- Rule Alpha.\n", encoding="utf-8")
            (r_div / "CLAUDE.md").write_text("# B\n- Rule Beta.\n", encoding="utf-8")

            # Check synced-only manifest -> peer_file_drift == False, peer_file_drift_rate == 0.0
            m_sync = base / "m_sync.json"
            m_sync.write_text(
                json.dumps([{"id": "synced", "path": str(r_synced), "category": "clean"}]),
                encoding="utf-8",
            )
            d_sync = mod.run_wild_corpus_audit(m_sync, out_dir=base / "out_sync")
            self.assertEqual(d_sync["n_multi_file_repos"], 1)
            self.assertEqual(d_sync["n_peer_drift_repos"], 0)
            self.assertEqual(d_sync["peer_file_drift_rate"], 0.0)
            self.assertFalse(d_sync["repos"][0]["peer_file_drift"])

            # Check combined manifest (1 clean synced + 1 tampered + 1 divergent -> 2/3 drifted)
            m_all = base / "m_all.json"
            m_all.write_text(
                json.dumps(
                    [
                        {"id": "synced", "path": str(r_synced), "category": "clean"},
                        {"id": "tampered", "path": str(r_tampered), "category": "tampered"},
                        {"id": "divergent", "path": str(r_div), "category": "drift"},
                    ]
                ),
                encoding="utf-8",
            )
            d_all = mod.run_wild_corpus_audit(m_all, out_dir=base / "out_all")
            by_id = {r["id"]: r for r in d_all["repos"]}
            self.assertFalse(by_id["synced"]["peer_file_drift"])
            self.assertTrue(by_id["tampered"]["peer_file_drift"])
            self.assertTrue(by_id["divergent"]["peer_file_drift"])
            self.assertEqual(d_all["n_multi_file_repos"], 3)
            self.assertEqual(d_all["n_peer_drift_repos"], 2)
            self.assertEqual(d_all["peer_file_drift_rate"], 66.67)

    def test_b5_strict_github_slug_and_branch_validation(self) -> None:
        mod = _load_audit_module()
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td) / "cache"
            for bad_slug in ("./repo", "owner/.", "owner/..", "-X/repo", "--help/repo", "owner-/repo", "owner/-bad"):
                with self.assertRaises(ValueError, msg=f"Should reject slug {bad_slug!r}"):
                    mod.fetch_github_repo_to_cache(
                        {"id": "bad", "repo": bad_slug, "default_branch": "main"},
                        cache_dir=cache_dir,
                        delay_ms=0,
                    )
            for bad_branch in (".", "..", "a/../b", "a/./b", "-main", "/main", "main/", "main.lock", "a//b"):
                with self.assertRaises(ValueError, msg=f"Should reject branch {bad_branch!r}"):
                    mod.fetch_github_repo_to_cache(
                        {"id": "bad", "repo": "owner/repo", "default_branch": bad_branch},
                        cache_dir=cache_dir,
                        delay_ms=0,
                    )
            # Valid slugs and branches pass validator helpers
            self.assertEqual(mod._validate_github_repo_slug("octo-cat/my.repo_1"), "octo-cat/my.repo_1")
            self.assertEqual(mod._validate_github_branch("release/v1.0", repo_slug="octo-cat/my.repo_1"), "release/v1.0")

    def test_p1_format_lint_github_strips_windows_drive_prefix(self) -> None:
        synthetic_report = {
            "findings": [
                {
                    "rule_id": "AMD002",
                    "rule_name": "checklist-tax",
                    "severity": "warning",
                    "file": r"C:\Users\victim\AGENTS.md",
                    "line": 3,
                    "message": "Checklist directive.",
                    "suggestion": "Trim.",
                }
            ]
        }
        rendered = format_lint_github(synthetic_report)
        self.assertNotIn("C%3A", rendered)
        self.assertNotIn("C:", rendered)
        self.assertIn("file=Users/victim/AGENTS.md,line=3,", rendered)

    def test_p2_duplicate_heading_survives_when_second_section_has_remaining_bullets(self) -> None:
        raw = (
            "# Project Guide\n\n"
            "## Rules\n"
            "- Read every file in the workspace.\n\n"
            "## Rules\n"
            "- Run `pytest -q` once before committing.\n"
        )
        fixed, _ = fix_markdown_text(raw, rules="AMD002,AMD006")
        self.assertIn("## Rules\n", fixed)
        self.assertIn("- Run `pytest -q` once before committing.", fixed)
        self.assertNotIn("Read every file", fixed)
        self.assertEqual(fixed.count("## Rules"), 1)
        # Strict idempotency
        fixed2, _ = fix_markdown_text(fixed, rules="AMD002,AMD006")
        self.assertEqual(fixed2, fixed)


if __name__ == "__main__":
    unittest.main()
