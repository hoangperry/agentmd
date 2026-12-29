"""Unit tests for acceptance gate, split isolation, mutation boundaries, and causal tracking."""

from __future__ import annotations

import unittest

from rsilab.gate import build_meta_feedback, evaluate_candidate
from rsilab.harness import (
    MAX_PROMPT_CHARS,
    compute_harness_hash,
    validate_harness_files,
    validate_patch_payload,
)
from rsilab.models import AttemptResult, HarnessSnapshot


def _make_harness(
    name: str,
    *,
    coding_session: str = "Read spec.md and test.",
    prompt_rules: str = "Use stdlib only.",
    tool_wrapper: str = "def main() -> int:\n    return 0\n",
) -> HarnessSnapshot:
    files = {
        "coding_session.md": coding_session,
        "prompt_rules.md": prompt_rules,
        "tool_wrapper.py": tool_wrapper,
    }
    return HarnessSnapshot(
        name=name,
        harness_dir=f"/virtual/{name}",
        files=files,
        content_hash=compute_harness_hash(files),
        meta={"name": name},
        prompt_chars=len(coding_session) + len(prompt_rules),
    )


def _make_result(
    task_id: str,
    *,
    split: str = "train",
    passed: bool = True,
    wrapper_invoked: bool = False,
    cluster: str = "",
) -> AttemptResult:
    return AttemptResult(
        task_id=task_id,
        split=split,
        family="spec_edge_cases",
        harness_name="test_h",
        repeat_index=0,
        passed=passed,
        score=1.0 if passed else 0.0,
        assertions_passed=8 if passed else 2,
        assertions_total=8,
        duration_seconds=0.1,
        num_turns=2,
        input_tokens=1000,
        output_tokens=100,
        thinking_tokens=0,
        cache_read_tokens=500,
        total_tokens=1100,
        final_state_clean=True,
        tool_wrapper_invoked=wrapper_invoked,
        error_cluster="" if passed else (cluster or "spec_edge_case"),
        error_excerpt="" if passed else "failed assertion",
        status="SUCCESS",
        exit_code=0,
    )


class TestGateAndBoundaries(unittest.TestCase):
    def setUp(self) -> None:
        self.heldout_ids = {"h01_rrule_expander", "h02_ini_roundtrip"}
        self.base_h = _make_harness("h0")

    def test_build_meta_feedback_raises_on_heldout_split(self) -> None:
        leaked = [
            _make_result("t01_semver_sorter", split="train", passed=True),
            _make_result("h01_rrule_expander", split="heldout", passed=False),
        ]
        with self.assertRaises(ValueError):
            build_meta_feedback(leaked, self.heldout_ids)

    def test_build_meta_feedback_raises_on_heldout_id_even_if_mislabeled_train(self) -> None:
        disguised = [
            _make_result("h02_ini_roundtrip", split="train", passed=False),
        ]
        with self.assertRaises(ValueError):
            build_meta_feedback(disguised, self.heldout_ids)

    def test_gate_accepts_strict_lift_with_zero_regressions(self) -> None:
        cand_h = _make_harness("h1", coding_session="Read spec.md, run tool_wrapper.py.")
        curr = [
            _make_result("t01_semver_sorter", passed=True),
            _make_result("t02_cron_next", passed=False),
        ]
        cand = [
            _make_result("t01_semver_sorter", passed=True, wrapper_invoked=True),
            _make_result("t02_cron_next", passed=True, wrapper_invoked=True),
        ]
        decision = evaluate_candidate(self.base_h, cand_h, curr, cand, self.heldout_ids)
        self.assertTrue(decision.accepted)
        self.assertEqual(decision.improved_tasks, ["t02_cron_next"])
        self.assertEqual(decision.regressed_tasks, [])
        self.assertGreater(decision.delta, 0.0)
        self.assertEqual(decision.causal_activation_rate, 1.0)
        self.assertEqual(decision.warnings, [])

    def test_gate_vetoes_regression_even_when_mean_increases(self) -> None:
        cand_h = _make_harness("h_reg", coding_session="Risky edit.")
        curr = [
            _make_result("t01_semver_sorter", passed=True),
            _make_result("t02_cron_next", passed=False),
            _make_result("t03_atomic_ledger", passed=False),
        ]
        # +2 tasks improved, -1 task regressed (mean rises 0.33 -> 0.67, MUST STILL VETO!)
        cand = [
            _make_result("t01_semver_sorter", passed=False),
            _make_result("t02_cron_next", passed=True),
            _make_result("t03_atomic_ledger", passed=True),
        ]
        decision = evaluate_candidate(self.base_h, cand_h, curr, cand, self.heldout_ids)
        self.assertFalse(decision.accepted)
        self.assertEqual(decision.regressed_tasks, ["t01_semver_sorter"])
        self.assertTrue(any("Zero-regression veto" in r for r in decision.reasons))

    def test_gate_rejects_equal_or_lower_mean(self) -> None:
        cand_h = _make_harness("h_flat", coding_session="No improvement.")
        curr = [
            _make_result("t01_semver_sorter", passed=True),
            _make_result("t02_cron_next", passed=False),
        ]
        decision = evaluate_candidate(self.base_h, cand_h, curr, curr, self.heldout_ids)
        self.assertFalse(decision.accepted)
        self.assertTrue(any("No strict mean lift" in r for r in decision.reasons))

    def test_causal_activation_warns_possible_non_causal_lift(self) -> None:
        cand_h = _make_harness(
            "h_wrapper_unused",
            tool_wrapper="import os\ndef main() -> int:\n    return 0\n",
        )
        curr = [
            _make_result("t01_semver_sorter", passed=True, wrapper_invoked=False),
            _make_result("t02_cron_next", passed=False, wrapper_invoked=False),
        ]
        cand = [
            _make_result("t01_semver_sorter", passed=True, wrapper_invoked=True),
            _make_result("t02_cron_next", passed=True, wrapper_invoked=False),
        ]
        decision = evaluate_candidate(self.base_h, cand_h, curr, cand, self.heldout_ids)
        self.assertTrue(decision.accepted)
        self.assertTrue(decision.tool_wrapper_modified)
        self.assertEqual(decision.causal_activation_rate, 0.5)
        self.assertEqual(decision.newly_passing_wrapper_rate, 0.0)
        self.assertIn("possible_non_causal_lift", decision.warnings)

    def test_boundary_rejects_disallowed_files_and_path_traversal(self) -> None:
        for bad_path in [
            "../coding_session.md",
            "src/rsilab/cli.py",
            "hidden_verify.py",
            "meta.json",
            "tasks/train/t01_semver_sorter/spec.md",
        ]:
            _, errs = validate_patch_payload(
                {"files": {bad_path: "malicious"}},
                self.base_h.files,
            )
            self.assertTrue(errs, f"Expected rejection for path {bad_path!r}")

    def test_boundary_rejects_prompt_bloat_over_6000_chars(self) -> None:
        big = "x" * (MAX_PROMPT_CHARS + 1)
        _, errs = validate_patch_payload(
            {"files": {"coding_session.md": big}},
            self.base_h.files,
        )
        self.assertTrue(any("bloat" in e.lower() for e in errs), f"Expected bloat error, got {errs}")

    def test_tool_wrapper_rejects_syntax_error_and_forbidden_imports(self) -> None:
        bad_wrappers = [
            ("syntax error", "def broken(:\n    pass\n"),
            ("non-stdlib requests", "import requests\ndef main(): return 0\n"),
            ("forbidden urllib", "import urllib.request\ndef main(): return 0\n"),
            ("forbidden socket", "from socket import socket\ndef main(): return 0\n"),
            ("forbidden eval", "def main():\n    eval('1+1')\n    return 0\n"),
            ("forbidden shell=True attribute", "import subprocess\nsubprocess.run('ls', shell=True)\n"),
            ("forbidden shell=True direct name", "from subprocess import run\nrun('ls', shell=True)\n"),
            ("forbidden builtins import", "import builtins\ndef main(): return 0\n"),
            ("forbidden importlib import", "import importlib\ndef main(): return 0\n"),
            ("forbidden importlib from-import", "from importlib import import_module\ndef main(): return 0\n"),
        ]
        for label, src in bad_wrappers:
            files = dict(self.base_h.files)
            files["tool_wrapper.py"] = src
            errs = validate_harness_files(files)
            self.assertTrue(errs, f"Expected validation error for {label}")


if __name__ == "__main__":
    unittest.main()
