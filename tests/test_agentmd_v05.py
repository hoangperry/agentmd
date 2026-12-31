"""Comprehensive unit & offline E2E test suite for agentmd v0.5.0 (`lint`, `mine`, `env`)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from rsilab import __version__
from rsilab.agentmd_cli import main as agentmd_main
from rsilab.linter import (
    LINT_RULES,
    SARIF_VERSION,
    discover_instruction_files,
    format_lint_json,
    format_lint_markdown,
    format_lint_sarif,
    format_lint_text,
    lint_repository,
    should_fail_lint,
    strip_fenced_code_blocks_preserve_lines,
)
from rsilab.repo_tasks import (
    RepoTask,
    RepoTaskSpec,
    _validate_env_dict,
    load_repo_manifest,
    verify_repo_manifest,
)
from rsilab.task_miner import (
    MAX_FAILURE_SNIPPET_CHARS,
    _build_verify_cmd,
    _sanitize_failure_snippet,
    format_mine_terminal,
    mine_repo_tasks,
)
from rsilab.cli_drivers import get_driver
from rsilab.md_pruner import run_audit, run_compile, run_prune


def _run_git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path) -> None:
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.name", "Test Author")
    _run_git(repo, "config", "user.email", "test@example.com")


def _commit_all(repo: Path, message: str) -> str:
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-m", message)
    return _run_git(repo, "rev-parse", "HEAD")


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


class TestLinterDiscoveryAndSecurity(unittest.TestCase):
    def test_discover_instruction_files_all_supported_patterns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            (root / "CLAUDE.md").write_text("# Claude\n", encoding="utf-8")
            (root / "GEMINI.md").write_text("# Gemini\n", encoding="utf-8")
            (root / ".cursorrules").write_text("rules\n", encoding="utf-8")
            (root / ".github").mkdir()
            (root / ".github" / "copilot-instructions.md").write_text("# Copilot\n", encoding="utf-8")
            (root / ".cursor" / "rules").mkdir(parents=True)
            (root / ".cursor" / "rules" / "style.mdc").write_text("style\n", encoding="utf-8")
            # Ignored directories must be skipped
            for skipped in (".git", "node_modules", ".venv", "runs", "dist", "build"):
                d = root / skipped
                d.mkdir(parents=True)
                (d / "AGENTS.md").write_text("# Ignored\n", encoding="utf-8")

            found = [p.relative_to(root.resolve()).as_posix() for p in discover_instruction_files(root)]
            self.assertEqual(
                found,
                [
                    ".cursor/rules/style.mdc",
                    ".cursorrules",
                    ".github/copilot-instructions.md",
                    "AGENTS.md",
                    "CLAUDE.md",
                    "GEMINI.md",
                ],
            )

    def test_discover_explicit_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "AGENTS.md").write_text("# Ignored when explicit\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs" / "CUSTOM.md").write_text("# Custom\n", encoding="utf-8")

            found = discover_instruction_files(root, explicit_files=["docs/CUSTOM.md"])
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].relative_to(root.resolve()).as_posix(), "docs/CUSTOM.md")

    def test_lint_rejects_escaping_symlink_auto_and_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as td_outer, tempfile.TemporaryDirectory() as td_repo:
            secret = Path(td_outer) / "outside.md"
            secret.write_text("# Secret outside repo\n", encoding="utf-8")
            repo = Path(td_repo)
            os.symlink(secret, repo / "AGENTS.md")

            with self.assertRaises(ValueError):
                discover_instruction_files(repo)
            with self.assertRaises(ValueError):
                lint_repository(repo, files=["AGENTS.md"])

    def test_lint_rejects_cyclic_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            os.symlink("link_b.md", repo / "AGENTS.md")
            os.symlink("AGENTS.md", repo / "link_b.md")

            with self.assertRaises(ValueError):
                discover_instruction_files(repo)
            with self.assertRaises(ValueError):
                lint_repository(repo, files=["AGENTS.md"])

    def test_lint_rejects_symlink_ancestor_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td_outer, tempfile.TemporaryDirectory() as td_repo:
            ext_rules = Path(td_outer) / "rules"
            ext_rules.mkdir()
            (ext_rules / "evil.mdc").write_text("# Evil\n", encoding="utf-8")
            repo = Path(td_repo)
            os.symlink(Path(td_outer), repo / ".cursor")

            with self.assertRaises(ValueError):
                discover_instruction_files(repo)
            with self.assertRaises(ValueError):
                lint_repository(repo, files=[".cursor/rules/evil.mdc"])

    def test_lint_rejects_escaping_package_json_and_makefile_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td_outer, tempfile.TemporaryDirectory() as td_repo:
            outer = Path(td_outer)
            ext_pkg = outer / "secret_pkg.json"
            ext_pkg.write_text(
                json.dumps({"scripts": {"outside_secret_script": "echo secret"}}),
                encoding="utf-8",
            )
            ext_mk = outer / "secret_Makefile"
            ext_mk.write_text("outside_secret_target:\n\techo secret\n", encoding="utf-8")

            # Root escaping package.json
            repo1 = Path(td_repo) / "r1"
            repo1.mkdir()
            (repo1 / "AGENTS.md").write_text("# Guide\nRun `npm run missing`.\n", encoding="utf-8")
            os.symlink(ext_pkg, repo1 / "package.json")
            with self.assertRaises(ValueError):
                lint_repository(repo1)

            # Root escaping Makefile
            repo2 = Path(td_repo) / "r2"
            repo2.mkdir()
            (repo2 / "AGENTS.md").write_text("# Guide\nRun `make missing`.\n", encoding="utf-8")
            os.symlink(ext_mk, repo2 / "Makefile")
            with self.assertRaises(ValueError):
                lint_repository(repo2)

            # Subdir escaping Makefile
            repo3 = Path(td_repo) / "r3"
            (repo3 / "sub").mkdir(parents=True)
            (repo3 / "sub" / "AGENTS.md").write_text("# Sub\nRun `make missing`.\n", encoding="utf-8")
            os.symlink(ext_mk, repo3 / "sub" / "Makefile")
            with self.assertRaises(ValueError):
                lint_repository(repo3)

    def test_lint_rejects_cyclic_package_json_makefile_and_cursor_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Cyclic package.json
            r_pkg = Path(td) / "r_pkg"
            r_pkg.mkdir()
            (r_pkg / "AGENTS.md").write_text("# Guide\nRun `npm run test`.\n", encoding="utf-8")
            os.symlink("package.json", r_pkg / "package.json")
            with self.assertRaises(ValueError):
                lint_repository(r_pkg)

            # Cyclic Makefile
            r_mk = Path(td) / "r_mk"
            r_mk.mkdir()
            (r_mk / "AGENTS.md").write_text("# Guide\nRun `make test`.\n", encoding="utf-8")
            os.symlink("Makefile", r_mk / "Makefile")
            with self.assertRaises(ValueError):
                lint_repository(r_mk)

            # Cyclic .cursor/rules -> rules
            r_cur = Path(td) / "r_cur"
            (r_cur / ".cursor").mkdir(parents=True)
            os.symlink("rules", r_cur / ".cursor" / "rules")
            with self.assertRaises(ValueError):
                discover_instruction_files(r_cur)
            with self.assertRaises(ValueError):
                lint_repository(r_cur)

    def test_lint_empty_repo_graceful(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "README.md").write_text("# Plain repo\n", encoding="utf-8")
            rep = lint_repository(repo)
            self.assertEqual(rep["summary"]["files_scanned"], 0)
            self.assertEqual(rep["summary"]["score"], 100)
            self.assertEqual(rep["findings"], [])
            sarif = json.loads(format_lint_sarif(rep))
            self.assertEqual(sarif["version"], SARIF_VERSION)
            self.assertEqual(sarif["runs"][0]["results"], [])
            self.assertIn("no instruction files discovered", format_lint_text(rep).lower())


class TestLinterRulesAndFences(unittest.TestCase):
    def test_amd001_prompt_bloat_clean_warning_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            # Clean (< 3000)
            (repo / "AGENTS.md").write_text("# Compact\nUse a 4-6 turn budget and stop when green.\n", encoding="utf-8")
            rep_clean = lint_repository(repo)
            self.assertEqual([f for f in rep_clean["findings"] if f["rule_id"] == "AMD001"], [])

            # Warning (3001..6000)
            (repo / "AGENTS.md").write_text(
                "# Compact\n## Core\nTurn budget: stop when green.\n## Heavy Section\n" + ("x " * 1700) + "\n",
                encoding="utf-8",
            )
            rep_warn = lint_repository(repo)
            amd1_w = [f for f in rep_warn["findings"] if f["rule_id"] == "AMD001"]
            self.assertEqual(len(amd1_w), 1)
            self.assertEqual(amd1_w[0]["severity"], "warning")
            self.assertEqual(amd1_w[0]["details"]["heaviest_section"], "s02_heavy_section")

            # Error (> 6000)
            (repo / "AGENTS.md").write_text(
                "# Compact\n## Core\nTurn budget: stop when green.\n## Giant Section\n" + ("y " * 3200) + "\n",
                encoding="utf-8",
            )
            rep_err = lint_repository(repo)
            amd1_e = [f for f in rep_err["findings"] if f["rule_id"] == "AMD001"]
            self.assertEqual(len(amd1_e), 1)
            self.assertEqual(amd1_e[0]["severity"], "error")

    def test_amd002_checklist_tax_phrases_positive_and_negative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Rules\n"
                "- Read every file before editing.\n"
                "- Check requirements item by item.\n"
                "- Double-check everything and re-run the full suite after every edit.\n"
                "- Review the output line by line.\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)
            amd2 = [f for f in rep["findings"] if f["rule_id"] == "AMD002"]
            self.assertEqual(len(amd2), 4)
            self.assertEqual([f["line"] for f in amd2], [2, 3, 4, 5])

            # Negative: concise targeted instructions
            (repo / "AGENTS.md").write_text(
                "# Rules\nRead only the failing module and run targeted tests once.\n",
                encoding="utf-8",
            )
            rep2 = lint_repository(repo)
            self.assertEqual([f for f in rep2["findings"] if f["rule_id"] == "AMD002"], [])

    def test_amd002_checklist_tax_sequential_steps_positive_and_negative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            # Positive: 6-step pre-finish audit checklist
            (repo / "AGENTS.md").write_text(
                "# Workflow\n"
                "## Pre-Finish Audit Checklist\n"
                "1. Inspect git status\n"
                "2. Check formatting\n"
                "3. Verify docstrings\n"
                "4. Run linter\n"
                "5. Run unit tests\n"
                "6. Summarize changes\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)
            amd2 = [f for f in rep["findings"] if f["rule_id"] == "AMD002"]
            self.assertEqual(len(amd2), 1)
            self.assertEqual(amd2[0]["line"], 3)
            self.assertEqual(amd2[0]["details"]["steps"], 6)

            # Negative: 6-item neutral directory overview without checklist/audit semantics
            (repo / "AGENTS.md").write_text(
                "# Architecture\n"
                "- api: HTTP handlers\n"
                "- core: domain logic\n"
                "- models: dataclasses\n"
                "- storage: sqlite adapter\n"
                "- cli: entrypoint\n"
                "- web: frontend bundle\n",
                encoding="utf-8",
            )
            rep2 = lint_repository(repo)
            self.assertEqual([f for f in rep2["findings"] if f["rule_id"] == "AMD002"], [])

    def test_amd003_generic_boilerplate_severity_scaling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            # 1 hit -> info
            (repo / "AGENTS.md").write_text("# Notes\nAlways follow best practices.\n", encoding="utf-8")
            rep1 = lint_repository(repo)
            amd3_1 = [f for f in rep1["findings"] if f["rule_id"] == "AMD003"]
            self.assertEqual(len(amd3_1), 1)
            self.assertEqual(amd3_1[0]["severity"], "info")

            # 2+ hits -> warning
            (repo / "AGENTS.md").write_text(
                "# Notes\n"
                "- Write clean, maintainable code.\n"
                "- Handle edge cases carefully.\n"
                "- Think step by step and add appropriate comments.\n",
                encoding="utf-8",
            )
            rep2 = lint_repository(repo)
            amd3_2 = [f for f in rep2["findings"] if f["rule_id"] == "AMD003"]
            self.assertEqual(len(amd3_2), 3)
            self.assertTrue(all(f["severity"] == "warning" for f in amd3_2))

    def test_amd004_stale_file_path_positive_and_negative_filters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "src").mkdir()
            (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "AGENTS.md").write_text(
                "# Paths\n"
                "- Real path: `src/app.py`\n"
                "- Missing code: `src/deleted_helper.py`\n"
                "- Missing doc: `docs/legacy_guide.md`\n"
                "- URL ok: `https://example.com/foo/bar.py`\n"
                "- Flag ok: `--fail-on`\n"
                "- Placeholder ok: `src/<module>.py` and `{out_dir}/report.md`\n"
                "- Glob ok: `src/*.py`\n"
                "- Version ok: `v0.5.0`\n"
                "- Dotted API ok: `pkg.module.ClassName.method`\n"
                "- Ratio ok: `4/4` and `train/heldout`\n"
                "- Generated runtime ok: `.agentmd/runs/out.json`, `runs/exp/log.txt`, `AGENTS.pruned.md`, `pruned.diff`, `audit_report.md`, `tasks.json`\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)
            amd4 = [f for f in rep["findings"] if f["rule_id"] == "AMD004"]
            self.assertEqual(
                [(f["line"], f["details"]["referenced_path"]) for f in amd4],
                [(3, "src/deleted_helper.py"), (4, "docs/legacy_guide.md")],
            )

    def test_amd005_broken_package_json_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "package.json").write_text(
                json.dumps({"name": "demo", "scripts": {"test": "vitest", "build": "vite build"}}),
                encoding="utf-8",
            )
            (repo / "AGENTS.md").write_text(
                "# Commands\n"
                "- Good: `npm run test`, `pnpm build`, `pnpm install`, `yarn add foo`, `bun run build`\n"
                "- Bad npm: `npm run lint-missing`\n"
                "- Bad pnpm: `pnpm typecheck-gone`\n"
                "- Bad yarn: `yarn ghost-cmd`\n"
                "- Bad bun: `bun run missing-bun`\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)
            amd5 = [f for f in rep["findings"] if f["rule_id"] == "AMD005"]
            self.assertEqual(
                [(f["line"], f["details"]["script"]) for f in amd5],
                [
                    (3, "lint-missing"),
                    (4, "typecheck-gone"),
                    (5, "ghost-cmd"),
                    (6, "missing-bun"),
                ],
            )

    def test_amd005_broken_makefile_targets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "Makefile").write_text(
                ".PHONY: test build\n"
                "test:\n\tpython3 -m unittest\n"
                "build:\n\techo build\n",
                encoding="utf-8",
            )
            (repo / "AGENTS.md").write_text(
                "# Make\n"
                "- Good: `make test` and `make -j4 build`\n"
                "- Bad: `make deploy-legacy`\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)
            amd5 = [f for f in rep["findings"] if f["rule_id"] == "AMD005"]
            self.assertEqual(len(amd5), 1)
            self.assertEqual(amd5[0]["line"], 3)
            self.assertEqual(amd5[0]["details"]["target"], "deploy-legacy")

    def test_amd006_cross_file_duplication_positive_and_negative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            shared_block = (
                "## Repository Invariants\n"
                "Keep all parsers pure Python standard library only without adding third party dependencies. "
                "Preserve deterministic JSON serialization order, strict path traversal guards, and targeted "
                "unittest verification commands before completing any repository patch.\n"
            )
            (repo / "AGENTS.md").write_text("# Agents\n" + shared_block, encoding="utf-8")
            (repo / "CLAUDE.md").write_text("# Claude\n" + shared_block, encoding="utf-8")
            rep = lint_repository(repo)
            amd6 = [f for f in rep["findings"] if f["rule_id"] == "AMD006"]
            self.assertEqual(len(amd6), 1)
            self.assertEqual(amd6[0]["file"], "CLAUDE.md")
            self.assertGreaterEqual(amd6[0]["details"]["jaccard"], 0.55)

            # Distinct content should not trigger AMD006
            (repo / "CLAUDE.md").write_text(
                "# Claude\n## Frontend Build\nRun Vite bundling inside web folder with React strict mode enabled for browser snapshots.\n",
                encoding="utf-8",
            )
            rep2 = lint_repository(repo)
            self.assertEqual([f for f in rep2["findings"] if f["rule_id"] == "AMD006"], [])

    def test_amd007_missing_turn_budget_positive_and_negative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            # Short file (< 800 chars) -> no AMD007
            (repo / "AGENTS.md").write_text("# Short\nKeep code deterministic.\n", encoding="utf-8")
            self.assertEqual([f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD007"], [])

            # >= 800 chars without turn budget -> AMD007 info
            body = "# Project Guide\n" + ("Domain rule: preserve strict CSV schema validation.\n" * 20)
            (repo / "AGENTS.md").write_text(body, encoding="utf-8")
            amd7 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD007"]
            self.assertEqual(len(amd7), 1)
            self.assertEqual(amd7[0]["severity"], "info")
            self.assertIn("turn-budget-core", amd7[0]["suggestion"])

            # >= 800 chars WITH turn budget -> clean
            (repo / "AGENTS.md").write_text(
                body + "\n## Turn Budget\nAim for 4-6 turns with batched edits and stop when green.\n",
                encoding="utf-8",
            )
            self.assertEqual([f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD007"], [])

    def test_amd008_conflicting_directives_intra_and_cross_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Policy\n"
                "- Always use pnpm for scripts.\n"
                "- Never run the full test suite locally.\n",
                encoding="utf-8",
            )
            (repo / "CLAUDE.md").write_text(
                "# Claude Policy\n"
                "- Always use npm for all packages.\n"
                "- Always run the full test suite before replying.\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)
            amd8 = [f for f in rep["findings"] if f["rule_id"] == "AMD008"]
            self.assertEqual(len(amd8), 2)
            cats = {f["details"]["category"] for f in amd8}
            self.assertEqual(cats, {"package_manager", "full-test-suite"})
            pm_finding = next(f for f in amd8 if f["details"]["category"] == "package_manager")
            self.assertEqual(pm_finding["severity"], "error")

    def test_fenced_code_block_immunity_backticks_and_tildes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "package.json").write_text(json.dumps({"scripts": {"test": "echo ok"}}), encoding="utf-8")
            content = (
                "# Good Instructions\n"
                "```markdown\n"
                "Read every file line by line and double-check everything.\n"
                "Write clean, maintainable code and follow best practices.\n"
                "Edit `src/totally_missing_example.py` and run `npm run nonexistent`.\n"
                "Always use pnpm. Always use npm.\n"
                "```\n"
                "~~~text\n"
                "Re-run the full suite after every edit and check `docs/ghost_tilde.md`.\n"
                "~~~\n"
                "Real stale path on line 11: `src/real_missing_after_fences.py`\n"
            )
            (repo / "AGENTS.md").write_text(content, encoding="utf-8")

            masked, mask_flags = strip_fenced_code_blocks_preserve_lines(content)
            self.assertEqual(len(masked.splitlines()), len(content.splitlines()))
            self.assertTrue(mask_flags[2])
            self.assertTrue(mask_flags[8])
            self.assertFalse(mask_flags[10])

            rep = lint_repository(repo)
            # ONLY line 11 AMD004 should fire; zero false positives from inside either fence!
            self.assertEqual(len(rep["findings"]), 1)
            self.assertEqual(rep["findings"][0]["rule_id"], "AMD004")
            self.assertEqual(rep["findings"][0]["line"], 11)
            self.assertEqual(rep["findings"][0]["details"]["referenced_path"], "src/real_missing_after_fences.py")

    def test_amd001_exact_thresholds_3000_and_6000(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            base = "Turn budget: stop when green.\n"
            for length, expected_sev in ((3000, None), (3001, "warning"), (6000, "warning"), (6001, "error")):
                text = base + ("a" * (length - len(base)))
                self.assertEqual(len(text), length)
                (repo / "AGENTS.md").write_text(text, encoding="utf-8")
                amd1 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD001"]
                if expected_sev is None:
                    self.assertEqual(amd1, [], f"Expected clean at length={length}")
                else:
                    self.assertEqual(len(amd1), 1)
                    self.assertEqual(amd1[0]["severity"], expected_sev)

    def test_amd004_nested_instruction_file_relative_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            sub = repo / "examples" / "demo"
            sub.mkdir(parents=True)
            (sub / "calc.py").write_text("x = 1\n", encoding="utf-8")
            (sub / "AGENTS.md").write_text(
                "# Demo\nKeep `calc.py` pure stdlib and ignore `missing_nested.py`.\n",
                encoding="utf-8",
            )
            amd4 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD004"]
            self.assertEqual(len(amd4), 1)
            self.assertEqual(amd4[0]["details"]["referenced_path"], "missing_nested.py")

    def test_amd005_no_package_json_or_makefile_no_false_positives(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Guide\nRun `npm run test` or `make check`.\n",
                encoding="utf-8",
            )
            amd5 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD005"]
            self.assertEqual(amd5, [])

    def test_amd005_prose_false_positive_immunity_and_explicit_hits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest", "build": "vite build"}}),
                encoding="utf-8",
            )
            (repo / "Makefile").write_text("test:\n\techo ok\n", encoding="utf-8")
            # Plain English prose using "pnpm for", "yarn with", "make sure" must NOT trigger AMD005
            (repo / "AGENTS.md").write_text(
                "# Workflow\n"
                "Always use pnpm for packages and make sure tests pass before replying.\n"
                "Prefer yarn workspaces when appropriate and make changes minimal.\n",
                encoding="utf-8",
            )
            amd5_prose = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD005"]
            self.assertEqual(amd5_prose, [])

            # Backticked `make missing-target` and explicit `npm run` / `pnpm run` / `yarn run` DO trigger AMD005
            (repo / "AGENTS.md").write_text(
                "# Commands\n"
                "Run `make missing-target` before merging.\n"
                "Or execute npm run missing-script directly.\n"
                "Also check pnpm run missing-pnpm and yarn run missing-yarn.\n",
                encoding="utf-8",
            )
            amd5_hits = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD005"]
            self.assertEqual(len(amd5_hits), 4)
            targets = {
                f["details"].get("target") or f["details"].get("script")
                for f in amd5_hits
            }
            self.assertEqual(
                targets,
                {"missing-target", "missing-script", "missing-pnpm", "missing-yarn"},
            )

    def test_amd006_ignores_short_repeated_headers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text("## Notes\nShort A.\n", encoding="utf-8")
            (repo / "CLAUDE.md").write_text("## Notes\nShort A.\n", encoding="utf-8")
            amd6 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD006"]
            self.assertEqual(amd6, [])

    def test_amd008_same_package_manager_positive_and_negative_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Tools\n- Always use npm for builds.\n- Never use npm in this repository.\n",
                encoding="utf-8",
            )
            amd8 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD008"]
            self.assertEqual(len(amd8), 1)
            self.assertEqual(amd8[0]["severity"], "error")
            self.assertEqual(amd8[0]["details"]["category"], "package_manager_negation")

    def test_amd008_consistent_directives_clean(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Tools\n- Always use pnpm for installs.\n- Never use npm or yarn.\n",
                encoding="utf-8",
            )
            amd8 = [f for f in lint_repository(repo)["findings"] if f["rule_id"] == "AMD008"]
            self.assertEqual(amd8, [])


class TestLinterScoringFormatsAndCLI(unittest.TestCase):
    def test_health_score_per_rule_cap_and_grade(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            # 10 stale paths should cap AMD004 deduction at 21 (not 70)
            lines = ["# Paths\n"] + [f"- `src/missing_{i}.py`\n" for i in range(10)]
            (repo / "AGENTS.md").write_text("".join(lines), encoding="utf-8")
            rep = lint_repository(repo)
            self.assertEqual(rep["summary"]["deductions_by_rule"]["AMD004"], 21)
            self.assertEqual(rep["summary"]["score"], 79)
            self.assertEqual(rep["summary"]["grade"], "C")

    def test_lint_sarif_210_and_all_formats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "AGENTS.md").write_text(
                "# Rules\n- Read every file line by line.\n- Check `src/missing.py`.\n",
                encoding="utf-8",
            )
            rep = lint_repository(repo)

            txt = format_lint_text(rep)
            md = format_lint_markdown(rep)
            js = json.loads(format_lint_json(rep))
            sarif = json.loads(format_lint_sarif(rep))

            self.assertIn("agentmd lint", txt)
            self.assertIn("Health:", txt)
            self.assertIn("## `agentmd lint` Report", md)
            self.assertIn("<details", md)
            self.assertEqual(js["schema_version"], "1.0")
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertIn("$schema", sarif)
            driver = sarif["runs"][0]["tool"]["driver"]
            self.assertEqual(driver["name"], "agentmd")
            self.assertEqual(driver["version"], __version__)
            self.assertEqual(len(driver["rules"]), len(LINT_RULES))
            results = sarif["runs"][0]["results"]
            self.assertGreaterEqual(len(results), 2)
            for res in results:
                self.assertIn("ruleId", res)
                self.assertIn(res["level"], {"error", "warning", "note"})
                self.assertTrue(res["message"]["text"])
                loc = res["locations"][0]["physicalLocation"]
                self.assertEqual(loc["artifactLocation"]["uri"], "AGENTS.md")
                self.assertGreaterEqual(loc["region"]["startLine"], 1)

    def test_lint_cli_fail_on_exit_codes_and_out_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            out_sarif = repo / "out" / "lint.sarif"
            # Warning-only file
            (repo / "AGENTS.md").write_text("# Rules\nRead every file before editing.\n", encoding="utf-8")

            rc_none, _, _ = _run_cli(["lint", str(repo), "--fail-on", "none"])
            rc_warn, _, _ = _run_cli(["lint", str(repo), "--fail-on", "warning"])
            rc_err, _, _ = _run_cli(["lint", str(repo), "--fail-on", "error"])
            self.assertEqual(rc_none, 0)
            self.assertEqual(rc_warn, 1)
            self.assertEqual(rc_err, 0)

            # Error file (conflicting package managers)
            (repo / "AGENTS.md").write_text(
                "# Rules\nAlways use pnpm.\nAlways use npm.\n",
                encoding="utf-8",
            )
            rc_err2, stdout_s, _ = _run_cli(
                ["lint", str(repo), "--format", "sarif", "--fail-on", "error", "--out", str(out_sarif)]
            )
            self.assertEqual(rc_err2, 1)
            self.assertTrue(out_sarif.is_file())
            self.assertIn("Wrote sarif lint report", stdout_s)
            parsed = json.loads(out_sarif.read_text(encoding="utf-8"))
            self.assertEqual(parsed["version"], "2.1.0")
            self.assertTrue(should_fail_lint(lint_repository(repo), "error"))

    def test_cli_version_is_051(self) -> None:
        self.assertEqual(__version__, "0.5.1")
        rc, out, _ = _run_cli(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn("0.5.1", out)

    def test_lint_cli_repeatable_file_and_json_markdown_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "a.md").write_text("# A\nAlways use pnpm.\n", encoding="utf-8")
            (repo / "b.md").write_text("# B\nAlways use yarn.\n", encoding="utf-8")

            rc_j, out_j, _ = _run_cli(
                ["lint", str(repo), "--file", "a.md", "--file", "b.md", "--format", "json"]
            )
            self.assertEqual(rc_j, 0)
            payload = json.loads(out_j)
            self.assertEqual(payload["summary"]["files_scanned"], 2)
            self.assertTrue(any(f["rule_id"] == "AMD008" for f in payload["findings"]))

            rc_m, out_m, _ = _run_cli(
                ["lint", str(repo), "--file", "a.md", "--format", "markdown"]
            )
            self.assertEqual(rc_m, 0)
            self.assertIn("## `agentmd lint` Report", out_m)


class TestRepoTasksEnvSupport(unittest.TestCase):
    def test_manifest_env_validation_and_security_blocks(self) -> None:
        self.assertIs(RepoTaskSpec, RepoTask)
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            manifest_path = repo / "tasks.json"
            base = {
                "schema_version": "1.0",
                "repo_path": ".",
                "base_ref": "HEAD",
                "target_file": "AGENTS.md",
                "tasks": [
                    {
                        "id": "t01",
                        "title": "Demo",
                        "family": "bugfix",
                        "split": "train",
                        "prompt": "Fix it.",
                        "verify_cmd": ["python3", "-c", "print('ok')"],
                    }
                ],
            }
            # Valid env
            valid = json.loads(json.dumps(base))
            valid["tasks"][0]["env"] = {"PYTHONPATH": "src", "MY_FLAG": "1"}
            manifest_path.write_text(json.dumps(valid), encoding="utf-8")
            m = load_repo_manifest(manifest_path)
            self.assertEqual(m.tasks[0].env, {"PYTHONPATH": "src", "MY_FLAG": "1"})

            # Legacy without env still loads cleanly
            manifest_path.write_text(json.dumps(base), encoding="utf-8")
            m2 = load_repo_manifest(manifest_path)
            self.assertIsNone(m2.tasks[0].env)

            # Disallowed loader override rejected
            for bad_env in (
                {"LD_PRELOAD": "/tmp/evil.so"},
                {"DYLD_INSERT_LIBRARIES": "/tmp/evil.dylib"},
                {"BAD-KEY": "1"},
                {"PYTHONPATH": 123},
                "PYTHONPATH=src",
            ):
                bad = json.loads(json.dumps(base))
                bad["tasks"][0]["env"] = bad_env
                manifest_path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_repo_manifest(manifest_path)

    def test_src_layout_env_executes_verify_and_setup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "src" / "mylib").mkdir(parents=True)
            (repo / "src" / "mylib" / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
            (repo / "tests").mkdir()
            (repo / "tests" / "test_mylib.py").write_text(
                "import os, unittest\n"
                "from mylib import VALUE\n"
                "class T(unittest.TestCase):\n"
                "    def test_env_and_import(self):\n"
                "        self.assertEqual(VALUE, 42)\n"
                "        self.assertEqual(os.environ.get('CUSTOM_TOKEN'), 'ok')\n",
                encoding="utf-8",
            )
            manifest_path = repo / "tasks.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": ".",
                        "base_ref": "HEAD",
                        "target_file": "AGENTS.md",
                        "env": {"CUSTOM_TOKEN": "ok"},
                        "tasks": [
                            {
                                "id": "t01_src_layout",
                                "title": "Test src layout",
                                "family": "bugfix",
                                "split": "train",
                                "prompt": "Check src import.",
                                "verify_cmd": ["python3", "-m", "unittest", "tests/test_mylib.py"],
                                "env": {"PYTHONPATH": "src"},
                                "timeout_seconds": 30,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = verify_repo_manifest(manifest_path, dry_run=False)
            self.assertTrue(res["ok"], res)

    def test_audit_gracefully_falls_back_when_target_file_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            out_dir = Path(td) / "audit"
            repo.mkdir()
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            manifest_path = repo / "tasks.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": ".",
                        "base_ref": "HEAD",
                        "target_file": "AGENTS.md",
                        "tasks": [
                            {
                                "id": "t01",
                                "title": "Smoke",
                                "family": "bugfix",
                                "split": "train",
                                "prompt": "Check app.",
                                "verify_cmd": ["python3", "-c", "print('ok')"],
                                "timeout_seconds": 30,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            manifest = load_repo_manifest(manifest_path)
            rep = run_audit(
                manifest=manifest,
                driver=get_driver("mock"),
                model="",
                out_dir=out_dir,
                compare_turn_budget=True,
            )
            self.assertFalse(rep["target_file_exists"])
            self.assertIn("turn_budget", rep["variants"])

    def test_env_denylist_blocks_runtime_and_git_overrides(self) -> None:
        for blocked_key in (
            "PYTHONSTARTUP",
            "pythonstartup",
            "PYTHONHOME",
            "NODE_OPTIONS",
            "PERL5OPT",
            "RUBYOPT",
            "GIT_SSH_COMMAND",
            "GIT_EXEC_PATH",
        ):
            with self.assertRaises(ValueError, msg=f"Expected ValueError for {blocked_key}"):
                _validate_env_dict({blocked_key: "/tmp/hook"}, label="env")

    def test_run_audit_prune_compile_reject_escaping_symlink_target_file(self) -> None:
        with tempfile.TemporaryDirectory() as td_outer, tempfile.TemporaryDirectory() as td_repo:
            secret = Path(td_outer) / "outside_secret.md"
            secret.write_text("# Secret outside repo\n", encoding="utf-8")

            repo = Path(td_repo) / "repo"
            repo.mkdir()
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            os.symlink(secret, repo / "AGENTS.md")

            manifest_path = repo / "tasks.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "repo_path": ".",
                        "base_ref": "HEAD",
                        "target_file": "AGENTS.md",
                        "tasks": [
                            {
                                "id": "t01",
                                "title": "Smoke",
                                "family": "bugfix",
                                "split": "train",
                                "prompt": "Check app.",
                                "verify_cmd": ["python3", "-c", "print('ok')"],
                                "timeout_seconds": 30,
                            },
                            {
                                "id": "t02",
                                "title": "Heldout",
                                "family": "bugfix",
                                "split": "heldout",
                                "prompt": "Check app heldout.",
                                "verify_cmd": ["python3", "-c", "print('ok')"],
                                "timeout_seconds": 30,
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            manifest = load_repo_manifest(manifest_path)
            driver = get_driver("mock")

            with self.assertRaises(ValueError):
                run_audit(manifest=manifest, driver=driver, model="", out_dir=Path(td_repo) / "audit")
            with self.assertRaises(ValueError):
                run_prune(manifest=manifest, driver=driver, model="", out_dir=Path(td_repo) / "prune")
            with self.assertRaises(ValueError):
                run_compile(
                    manifest=manifest,
                    driver=driver,
                    exec_model="",
                    meta_model="",
                    out_dir=Path(td_repo) / "compile",
                    rounds=1,
                )


class TestTaskMinerSyntheticRepos(unittest.TestCase):
    def _make_synthetic_repo(self, root: Path) -> None:
        _init_git_repo(root)
        (root / "AGENTS.md").write_text(
            "# Demo Repo Instructions\n\n"
            "## Core Rules\n"
            "- Keep `src/calc/ops.py` pure stdlib.\n"
            "- Run `PYTHONPATH=src python3 -m unittest tests/test_ops.py`.\n\n"
            "## Exhaustive Audit Checklist\n"
            "- Read every file line by line and double-check everything before editing.\n"
            "- Re-run the full suite after every edit and check item by item.\n",
            encoding="utf-8",
        )
        (root / "src" / "calc").mkdir(parents=True)
        (root / "src" / "calc" / "__init__.py").write_text("", encoding="utf-8")
        (root / "src" / "calc" / "ops.py").write_text(
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def div(a, b):\n"
            "    return a / b\n\n"
            "def clamp(x, lo, hi):\n"
            "    return max(lo, min(hi, x))\n\n"
            "def slug(s):\n"
            "    return s.lower()\n",
            encoding="utf-8",
        )
        (root / "tests").mkdir()
        (root / "tests" / "test_ops.py").write_text(
            "import unittest\n"
            "from calc.ops import add, div, clamp, slug\n\n"
            "class TestOps(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(1, 2), 3)\n",
            encoding="utf-8",
        )
        _commit_all(root, "chore: initial calc package")

    def test_mine_accepts_bugfix_and_rejects_parent_passed_and_head_failed(self) -> None:
        with tempfile.TemporaryDirectory() as td_repo, tempfile.TemporaryDirectory() as td_out:
            repo = Path(td_repo)
            out = Path(td_out) / "mined"
            self._make_synthetic_repo(repo)

            # Commit 1 (GENUINE BUGFIX): fix div by zero -> parent fails, head passes!
            (repo / "src" / "calc" / "ops.py").write_text(
                "def add(a, b):\n"
                "    return a + b\n\n"
                "def div(a, b):\n"
                "    # UNIQUE_SOLUTION_MARKER_DIV_GUARD\n"
                "    if b == 0:\n"
                "        raise ValueError('zero denominator')\n"
                "    return a / b\n\n"
                "def clamp(x, lo, hi):\n"
                "    return max(lo, min(hi, x))\n\n"
                "def slug(s):\n"
                "    return s.lower()\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_ops.py").write_text(
                "import unittest\n"
                "from calc.ops import add, div, clamp, slug\n\n"
                "class TestOps(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 3)\n"
                "    def test_div_zero(self):\n"
                "        with self.assertRaises(ValueError):\n"
                "            div(10, 0)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: guard zero division in div()")

            # Commit 2 (PARENT PASSED): test already passes on parent -> MUST BE REJECTED!
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8") + "# harmless comment\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_ops.py").write_text(
                (repo / "tests" / "test_ops.py").read_text(encoding="utf-8")
                + "    def test_always_true(self):\n        self.assertEqual(add(2, 2), 4)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: add tautology check")

            # Commit 3 (HEAD FAILED): broken test fails on head -> MUST BE REJECTED!
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8") + "# broken attempt\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_ops.py").write_text(
                (repo / "tests" / "test_ops.py").read_text(encoding="utf-8")
                + "    def test_broken_head(self):\n        self.assertEqual(add(2, 2), 999)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: broken test commit")

            before_hash = _tree_sha256(repo)
            before_head = _run_git(repo, "rev-parse", "HEAD")

            report = mine_repo_tasks(repo, out, limit=4, scan_commits=20, verify=True)

            # Verify source repo immutability
            self.assertEqual(_tree_sha256(repo), before_hash)
            self.assertEqual(_run_git(repo, "rev-parse", "HEAD"), before_head)
            self.assertEqual(_run_git(repo, "status", "--porcelain"), "")

            self.assertEqual(report["summary"]["tasks_accepted"], 1)
            self.assertEqual(report["summary"]["rejections"].get("parent_passed"), 1)
            self.assertEqual(report["summary"]["rejections"].get("head_failed"), 1)

            manifest_data = json.loads((out / "tasks.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest_data["tasks"]), 1)
            task = manifest_data["tasks"][0]
            self.assertEqual(task["env"], {"PYTHONPATH": "src"})
            self.assertTrue((out / task["patch_file"]).is_file())
            # Only accepted patch should remain on disk
            self.assertEqual(len(list((out / "patches").glob("*.patch"))), 1)
            # Non-spoiler check: solution code marker MUST NOT appear in prompt
            self.assertNotIn("UNIQUE_SOLUTION_MARKER_DIV_GUARD", task["prompt"])
            self.assertIn("src/calc/ops.py", task["prompt"])
            # Test-only patch must NOT touch src/
            patch_text = (out / task["patch_file"]).read_text(encoding="utf-8")
            self.assertIn("tests/test_ops.py", patch_text)
            self.assertNotIn("src/calc/ops.py", patch_text)
            # Report files exist
            self.assertTrue((out / "mine_report.json").is_file())
            self.assertTrue((out / "mine_report.md").is_file())
            self.assertIn("agentmd mine", format_mine_terminal(report))

    def test_mine_skips_merge_commits_and_rejects_deleted_only_tests(self) -> None:
        with tempfile.TemporaryDirectory() as td_repo, tempfile.TemporaryDirectory() as td_out:
            repo = Path(td_repo)
            out = Path(td_out) / "mined"
            self._make_synthetic_repo(repo)

            # Create a side branch and merge commit (should be skipped by --no-merges)
            _run_git(repo, "checkout", "-b", "side")
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8") + "# side\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_side.py").write_text(
                "import unittest\nclass TS(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "feat: side branch work")
            _run_git(repo, "checkout", "main")
            _run_git(repo, "merge", "--no-ff", "side", "-m", "Merge branch side")

            # Commit deleting the test file while editing source -> missing_test_file
            (repo / "tests" / "test_side.py").unlink()
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8") + "# after delete\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: remove old side test")

            report = mine_repo_tasks(repo, out, limit=4, scan_commits=20, verify=True)
            self.assertEqual(report["summary"]["tasks_accepted"], 0)
            self.assertEqual(report["summary"]["rejections"].get("missing_test_file"), 1)

    def test_mine_bugfix_only_priority_balanced_splits_and_no_file_hints(self) -> None:
        with tempfile.TemporaryDirectory() as td_repo, tempfile.TemporaryDirectory() as td_out:
            repo = Path(td_repo)
            self._make_synthetic_repo(repo)

            # Add 4 verified commits (2 bugfix, 2 feature)
            # 1) Feature: add mul
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8")
                + "\ndef mul(a, b):\n    return a * b\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_feat1.py").write_text(
                "import unittest\nfrom calc.ops import mul\nclass T1(unittest.TestCase):\n"
                "    def test_mul(self):\n        self.assertEqual(mul(3, 4), 12)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "feat: add mul helper")

            # 2) Bugfix: clamp inverted bounds
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8").replace(
                    "def clamp(x, lo, hi):\n    return max(lo, min(hi, x))",
                    "def clamp(x, lo, hi):\n    if lo > hi:\n        raise ValueError('bad bounds')\n    return max(lo, min(hi, x))",
                ),
                encoding="utf-8",
            )
            (repo / "tests" / "test_bug1.py").write_text(
                "import unittest\nfrom calc.ops import clamp\nclass TB1(unittest.TestCase):\n"
                "    def test_bounds(self):\n        with self.assertRaises(ValueError):\n            clamp(5, 10, 1)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: validate clamp lo > hi bounds")

            # 3) Feature: add sub
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8")
                + "\ndef sub(a, b):\n    return a - b\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_feat2.py").write_text(
                "import unittest\nfrom calc.ops import sub\nclass T2(unittest.TestCase):\n"
                "    def test_sub(self):\n        self.assertEqual(sub(9, 4), 5)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "feat: add sub helper")

            # 4) Bugfix: slug trims spaces
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8").replace(
                    "def slug(s):\n    return s.lower()",
                    "def slug(s):\n    return '-'.join(s.strip().lower().split())",
                ),
                encoding="utf-8",
            )
            (repo / "tests" / "test_bug2.py").write_text(
                "import unittest\nfrom calc.ops import slug\nclass TB2(unittest.TestCase):\n"
                "    def test_slug(self):\n        self.assertEqual(slug('  Hello World '), 'hello-world')\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: normalize whitespace in slug()")

            # All 4 with balanced split + no-file-hints
            out_all = Path(td_out) / "all"
            rep_all = mine_repo_tasks(
                repo, out_all, limit=4, split_ratio=0.5, include_file_hints=False, verify=True
            )
            self.assertEqual(rep_all["summary"]["tasks_accepted"], 4)
            self.assertEqual(rep_all["summary"]["train_tasks"], 2)
            self.assertEqual(rep_all["summary"]["heldout_tasks"], 2)
            # First two evaluated must be the two bugfix commits!
            self.assertTrue(rep_all["tasks"][0]["is_bugfix"])
            self.assertTrue(rep_all["tasks"][1]["is_bugfix"])
            # Prompts must omit source filename hint when include_file_hints=False
            m_all = json.loads((out_all / "tasks.json").read_text(encoding="utf-8"))
            for t in m_all["tasks"]:
                self.assertNotIn("Likely relevant source area", t["prompt"])

            # bugfix_only=True must keep only the 2 bugfix commits
            out_bf = Path(td_out) / "bf"
            rep_bf = mine_repo_tasks(repo, out_bf, limit=4, bugfix_only=True, verify=True)
            self.assertEqual(rep_bf["summary"]["tasks_accepted"], 2)
            self.assertTrue(all(t["is_bugfix"] for t in rep_bf["tasks"]))

            # --no-verify mode skips execution
            out_nv = Path(td_out) / "nv"
            rep_nv = mine_repo_tasks(repo, out_nv, limit=2, verify=False)
            self.assertEqual(rep_nv["summary"]["tasks_accepted"], 2)
            self.assertFalse(rep_nv["verified"])
            self.assertTrue(all(t["parent_exit_code"] is None for t in rep_nv["tasks"]))

    def test_verify_cmd_template_shell_false_expansion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            cmd = _build_verify_cmd(
                repo,
                ["tests/test_a.py", "tests/test_b.py"],
                verify_cmd_template="python3 -m unittest -v {test_files}",
            )
            self.assertEqual(
                cmd,
                ["python3", "-m", "unittest", "-v", "tests/test_a.py", "tests/test_b.py"],
            )
            # Quotes inside template are parsed by shlex.split before {test_files} expansion
            cmd2 = _build_verify_cmd(
                repo,
                ["tests/test_a.py"],
                verify_cmd_template="python3 -m unittest {test_files}",
            )
            self.assertEqual(cmd2, ["python3", "-m", "unittest", "tests/test_a.py"])

    def test_e2e_mine_verify_audit_prune_mock_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as td_repo, tempfile.TemporaryDirectory() as td_run:
            repo = Path(td_repo)
            run_root = Path(td_run)
            self._make_synthetic_repo(repo)

            # Add 2 verified bugfix commits so train & heldout both exist
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8").replace(
                    "def div(a, b):\n    return a / b",
                    "def div(a, b):\n    if b == 0:\n        raise ValueError('zero')\n    return a / b",
                ),
                encoding="utf-8",
            )
            (repo / "tests" / "test_ops.py").write_text(
                (repo / "tests" / "test_ops.py").read_text(encoding="utf-8")
                + "    def test_div0(self):\n        with self.assertRaises(ValueError):\n            div(1, 0)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: guard div zero")

            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8").replace(
                    "def slug(s):\n    return s.lower()",
                    "def slug(s):\n    return '-'.join(s.strip().lower().split())",
                ),
                encoding="utf-8",
            )
            (repo / "tests" / "test_slug.py").write_text(
                "import unittest\nfrom calc.ops import slug\nclass TS(unittest.TestCase):\n"
                "    def test_slug_trim(self):\n        self.assertEqual(slug(' Hi There '), 'hi-there')\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: slug whitespace handling")

            mined_dir = run_root / "mined"
            audit_dir = run_root / "audit"
            prune_dir = run_root / "prune"

            # 1. mine
            rc_mine, out_mine, _ = _run_cli(["mine", "--repo", str(repo), "--limit", "4", "--out", str(mined_dir)])
            self.assertEqual(rc_mine, 0, out_mine)
            tasks_json = mined_dir / "tasks.json"
            self.assertTrue(tasks_json.is_file())

            # 2. verify-tasks --dry-run
            rc_ver, out_ver, _ = _run_cli(["verify-tasks", "--tasks", str(tasks_json), "--dry-run"])
            self.assertEqual(rc_ver, 0, out_ver)
            self.assertIn("2/2 tasks (OK)", out_ver)

            # 3. audit --driver mock
            rc_aud, out_aud, _ = _run_cli(
                ["audit", "--tasks", str(tasks_json), "--driver", "mock", "--compare-turn-budget", "--out", str(audit_dir)]
            )
            self.assertEqual(rc_aud, 0, out_aud)
            self.assertTrue((audit_dir / "audit_report.json").is_file())

            # 4. prune --driver mock
            rc_pru, out_pru, _ = _run_cli(
                ["prune", "--tasks", str(tasks_json), "--driver", "mock", "--out", str(prune_dir)]
            )
            self.assertEqual(rc_pru, 0, out_pru)
            self.assertTrue((prune_dir / "prune_report.json").is_file())
            self.assertTrue((prune_dir / "pruned.diff").is_file())

    def test_mine_verify_cmd_autodetect_js_go_rust(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            # JS vitest
            (repo / "package.json").write_text(
                json.dumps({"devDependencies": {"vitest": "^2.0.0"}, "scripts": {"test": "vitest"}}),
                encoding="utf-8",
            )
            self.assertEqual(
                _build_verify_cmd(repo, ["src/foo.test.ts"]),
                ["npx", "vitest", "run", "src/foo.test.ts"],
            )
            # JS npm test
            (repo / "package.json").write_text(
                json.dumps({"scripts": {"test": "jest"}}),
                encoding="utf-8",
            )
            self.assertEqual(
                _build_verify_cmd(repo, ["src/foo.spec.js"]),
                ["npm", "test", "--", "src/foo.spec.js"],
            )
            # Go
            self.assertEqual(
                _build_verify_cmd(repo, ["pkg/math/add_test.go", "pkg/math/sub_test.go"]),
                ["go", "test", "./pkg/math"],
            )
            # Rust single integration test
            self.assertEqual(
                _build_verify_cmd(repo, ["tests/parser_integration.rs"]),
                ["cargo", "test", "--test", "parser_integration"],
            )

    def test_mine_invalid_parameters_and_non_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            non_git = Path(td) / "plain"
            out = Path(td) / "out"
            non_git.mkdir()
            with self.assertRaises(ValueError):
                mine_repo_tasks(non_git, out)
            with self.assertRaises(ValueError):
                mine_repo_tasks(non_git, out, limit=0)
            with self.assertRaises(ValueError):
                mine_repo_tasks(non_git, out, split_ratio=1.5)

    def test_mine_sanitizes_paths_and_clamps_failure_snippet(self) -> None:
        home_prefix = "/" + "Users" + "/"
        ws = Path("/private/tmp/agentmd_mine_abc/repo")
        repo = Path(home_prefix + "alice/projects/demo")
        raw = (
            f"Traceback in {ws}/tests/test_x.py and {repo}/src/x.py\n"
            f"Path {home_prefix}bob/secret/file.py and /tmp/run123/out.log\n"
            + ("E" * 2000)
        )
        sanitized = _sanitize_failure_snippet(raw, ws, repo)
        self.assertLessEqual(len(sanitized), MAX_FAILURE_SNIPPET_CHARS)
        self.assertNotIn(home_prefix, sanitized)
        self.assertNotIn("/tmp/run123", sanitized)

    def test_mine_max_source_files_and_max_diff_lines_filters(self) -> None:
        with tempfile.TemporaryDirectory() as td_repo, tempfile.TemporaryDirectory() as td_out:
            repo = Path(td_repo)
            out = Path(td_out) / "mined"
            self._make_synthetic_repo(repo)

            # Commit touching 3 source files (exceeds max_source_files=1)
            for name in ("a.py", "b.py", "c.py"):
                (repo / "src" / "calc" / name).write_text("X = 1\n", encoding="utf-8")
            (repo / "tests" / "test_abc.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: touch three modules")

            # Commit with large diff (exceeds max_diff_lines=10)
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8") + ("# line\n" * 30),
                encoding="utf-8",
            )
            (repo / "tests" / "test_big.py").write_text(
                "import unittest\nclass TB(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: large comment diff")

            rep = mine_repo_tasks(
                repo, out, limit=4, max_source_files=1, max_diff_lines=10, verify=False
            )
            self.assertEqual(rep["summary"]["tasks_accepted"], 0)
            self.assertGreaterEqual(rep["summary"]["rejections"].get("too_many_source_files", 0), 1)
            self.assertGreaterEqual(rep["summary"]["rejections"].get("diff_too_large", 0), 1)

    def test_mine_cli_flags_json_bugfix_only_no_verify_verify_cmd(self) -> None:
        with tempfile.TemporaryDirectory() as td_repo, tempfile.TemporaryDirectory() as td_out:
            repo = Path(td_repo)
            out = Path(td_out) / "cli_mined"
            self._make_synthetic_repo(repo)
            (repo / "src" / "calc" / "ops.py").write_text(
                (repo / "src" / "calc" / "ops.py").read_text(encoding="utf-8") + "\n# tweak\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_ops.py").write_text(
                (repo / "tests" / "test_ops.py").read_text(encoding="utf-8")
                + "    def test_extra(self):\n        self.assertEqual(add(5, 5), 10)\n",
                encoding="utf-8",
            )
            _commit_all(repo, "fix: tweak ops")

            rc, stdout_s, _ = _run_cli(
                [
                    "mine",
                    "--repo",
                    str(repo),
                    "--out",
                    str(out),
                    "--limit",
                    "2",
                    "--bugfix-only",
                    "--no-verify",
                    "--no-file-hints",
                    "--verify-cmd",
                    "python3 -m unittest -v {test_files}",
                    "--json",
                ]
            )
            self.assertEqual(rc, 0)
            payload = json.loads(stdout_s)
            self.assertEqual(payload["summary"]["tasks_accepted"], 1)
            self.assertFalse(payload["verified"])
            self.assertEqual(
                payload["tasks"][0]["verify_cmd"],
                ["python3", "-m", "unittest", "-v", "tests/test_ops.py"],
            )


if __name__ == "__main__":
    unittest.main()
