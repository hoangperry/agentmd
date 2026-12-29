"""Unit tests for v0.2 Level-1 Core upgrades: Pareto gate, stats, ablation, paper-tables, parallelism, and evolver fixes."""

from __future__ import annotations

import csv
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from rsilab.ablation import ABLATION_ORDER, run_ablation
from rsilab.cli import build_parser, main as cli_main
from rsilab.drivers import DriverOutput, MockDriver
from rsilab.evolver import (
    build_meta_prompt,
    evaluate_split,
    parse_meta_patch,
    run_evolution,
    validate_parallel,
)
from rsilab.gate import (
    assert_prior_rounds_train_only,
    evaluate_candidate,
    summarize_round_for_meta,
)
from rsilab.harness import FORBIDDEN_WRAPPER_IMPORTS, compute_harness_hash, load_harness
from rsilab.models import AttemptResult, GateDecision, HarnessSnapshot, RoundRecord
from rsilab.paper_tables import aggregate_paper_tables
from rsilab.stats import (
    bootstrap_ci,
    paired_bootstrap_diff_ci,
    paired_permutation_pvalue,
)
from rsilab.tasks import find_repo_root, load_tasks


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
    total_tokens: int = 1000,
    duration_seconds: float = 10.0,
    wrapper_invoked: bool = True,
) -> AttemptResult:
    return AttemptResult(
        task_id=task_id,
        split=split,
        family="spec_edge_cases",
        harness_name="test_h",
        repeat_index=0,
        passed=passed,
        score=1.0 if passed else 0.0,
        assertions_passed=10 if passed else 3,
        assertions_total=10,
        duration_seconds=duration_seconds,
        num_turns=2,
        input_tokens=total_tokens - 100,
        output_tokens=100,
        thinking_tokens=0,
        cache_read_tokens=200,
        total_tokens=total_tokens,
        final_state_clean=True,
        tool_wrapper_invoked=wrapper_invoked,
        error_cluster="" if passed else "spec_edge_case",
        error_excerpt="" if passed else "failed assertion",
        status="SUCCESS",
        exit_code=0,
    )


class TestParetoGate(unittest.TestCase):
    def setUp(self) -> None:
        self.heldout_ids = {"hh01_mini_buildsys"}
        self.curr_h = _make_harness("h0")
        self.cand_h = _make_harness("h1", coding_session="Concise spec audit.")

    def test_pareto_accepts_token_reduction_at_equal_accuracy(self) -> None:
        curr = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=2000, duration_seconds=10.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=2000, duration_seconds=10.0),
        ]
        cand = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=1600, duration_seconds=10.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=1600, duration_seconds=10.0),
        ]
        dec = evaluate_candidate(
            self.curr_h, self.cand_h, curr, cand, self.heldout_ids,
            gate_mode="pareto", min_efficiency_gain=0.15,
        )
        self.assertTrue(dec.accepted)
        self.assertEqual(dec.acceptance_type, "pareto_efficiency")
        self.assertEqual(dec.gate_mode, "pareto")
        self.assertEqual(dec.token_delta_pct, -20.0)
        self.assertEqual(dec.duration_delta_pct, 0.0)

    def test_pareto_accepts_duration_reduction_at_equal_accuracy(self) -> None:
        curr = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=2000, duration_seconds=10.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=2000, duration_seconds=10.0),
        ]
        cand = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=1950, duration_seconds=8.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=1950, duration_seconds=8.0),
        ]
        dec = evaluate_candidate(
            self.curr_h, self.cand_h, curr, cand, self.heldout_ids,
            gate_mode="pareto", min_efficiency_gain=0.15,
        )
        self.assertTrue(dec.accepted)
        self.assertEqual(dec.acceptance_type, "pareto_efficiency")
        self.assertEqual(dec.duration_delta_pct, -20.0)

    def test_pareto_rejects_under_15pct_efficiency_gain(self) -> None:
        curr = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=2000, duration_seconds=10.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=2000, duration_seconds=10.0),
        ]
        cand = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=1800, duration_seconds=9.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=1800, duration_seconds=9.0),
        ]
        dec = evaluate_candidate(
            self.curr_h, self.cand_h, curr, cand, self.heldout_ids,
            gate_mode="pareto", min_efficiency_gain=0.15,
        )
        self.assertFalse(dec.accepted)
        self.assertEqual(dec.acceptance_type, "rejected")
        self.assertEqual(dec.token_delta_pct, -10.0)

    def test_pareto_vetoes_regression_even_when_tokens_drop_50pct(self) -> None:
        curr = [
            _make_result("ht01_mini_vcs", passed=True, total_tokens=4000, duration_seconds=20.0),
            _make_result("ht02_mini_orm", passed=False, total_tokens=4000, duration_seconds=20.0),
        ]
        cand = [
            _make_result("ht01_mini_vcs", passed=False, total_tokens=2000, duration_seconds=10.0),
            _make_result("ht02_mini_orm", passed=True, total_tokens=2000, duration_seconds=10.0),
        ]
        dec = evaluate_candidate(
            self.curr_h, self.cand_h, curr, cand, self.heldout_ids,
            gate_mode="pareto", min_efficiency_gain=0.15,
        )
        self.assertFalse(dec.accepted)
        self.assertEqual(dec.acceptance_type, "rejected")
        self.assertEqual(dec.regressed_tasks, ["ht01_mini_vcs"])
        self.assertEqual(dec.token_delta_pct, -50.0)
        self.assertTrue(any("Zero-regression veto" in r for r in dec.reasons))

    def test_pareto_continues_past_train_saturation_with_costliest_tasks(self) -> None:
        repo_root = find_repo_root()
        seen_prompts: list[str] = []

        class SaturatedParetoDriver(MockDriver):
            def run_task(self, workspace_dir, prompt, model, timeout_sec, env, task_id, harness):
                # Always pass 100%, but lean harness cuts tokens by 35%
                is_lean = "token-efficient" in harness.files["prompt_rules.md"].lower()
                toks = 1300 if is_lean else 2000
                dur = 0.01 if is_lean else 0.02
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=dur,
                    num_turns=1 if is_lean else 3,
                    input_tokens=toks - 100,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=200,
                    total_tokens=toks,
                    simulated_grade={
                        "passed": True,
                        "assertions_passed": 10,
                        "assertions_total": 10,
                        "error_cluster": "",
                        "details": "pass",
                    },
                )

            def run_meta(self, work_dir, prompt, model, timeout_sec, round_index, current_harness):
                seen_prompts.append(prompt)
                patch = {
                    "rationale": "Compress prompt for token efficiency",
                    "target_files": ["prompt_rules.md"],
                    "files": {
                        "prompt_rules.md": "Token-efficient stdlib-only rules.\n",
                    },
                }
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response=json.dumps(patch),
                    duration_seconds=0.01,
                    num_turns=1,
                    input_tokens=500,
                    output_tokens=100,
                    thinking_tokens=0,
                    cache_read_tokens=100,
                    total_tokens=600,
                )

        with tempfile.TemporaryDirectory(prefix="rsilab_pareto_sat_") as td:
            exp_dir = Path(td) / "exp_pareto"
            summary = run_evolution(
                repo_root=repo_root,
                driver=SaturatedParetoDriver(),
                out_dir=exp_dir,
                suite="hard",
                gate_mode="pareto",
                min_efficiency_gain=0.15,
                max_rounds=1,
                repeats=1,
            )
            self.assertEqual(summary.stopped_reason, "completed_max_rounds")
            self.assertEqual(summary.rounds_proposed, 1)
            self.assertEqual(summary.rounds_accepted, 1)
            self.assertEqual(summary.rounds[0]["gate_decision"]["acceptance_type"], "pareto_efficiency")
            fb = json.loads((exp_dir / "rounds" / "round_1" / "meta_feedback.json").read_text(encoding="utf-8"))
            self.assertIn("costliest_tasks", fb)
            self.assertEqual(fb["optimization_mode"], "pareto_efficiency")
            self.assertTrue(all(t["task_id"].startswith("ht") for t in fb["costliest_tasks"]))
            self.assertIn("costliest_tasks", seen_prompts[0])

            # Confirm accuracy mode still stops early on train_saturated
            exp_acc = Path(td) / "exp_acc"
            summary_acc = run_evolution(
                repo_root=repo_root,
                driver=SaturatedParetoDriver(),
                out_dir=exp_acc,
                suite="hard",
                gate_mode="accuracy",
                max_rounds=1,
                repeats=1,
            )
            self.assertEqual(summary_acc.stopped_reason, "train_saturated")
            self.assertEqual(summary_acc.rounds_proposed, 0)


class TestStatsModule(unittest.TestCase):
    def test_bootstrap_ci_containment_and_reproducibility(self) -> None:
        vals = [0.0, 0.25, 0.5, 0.75, 1.0, 1.0, 0.5, 1.0]
        c1 = bootstrap_ci(vals, n_boot=2000, alpha=0.05, seed=123)
        c2 = bootstrap_ci(vals, n_boot=2000, alpha=0.05, seed=123)
        self.assertEqual(c1, c2)
        self.assertEqual(c1["n"], 8)
        self.assertLessEqual(c1["ci_low"], c1["mean"])
        self.assertLessEqual(c1["mean"], c1["ci_high"])
        self.assertGreater(c1["std"], 0.0)

        pdiff = paired_bootstrap_diff_ci([1.0, 1.0, 1.0, 1.0], [0.0, 0.5, 0.5, 0.0], n_boot=1000, seed=7)
        self.assertGreater(pdiff["mean_diff"], 0.0)
        self.assertLessEqual(pdiff["ci_low"], pdiff["mean_diff"])
        self.assertLessEqual(pdiff["mean_diff"], pdiff["ci_high"])

    def test_exact_permutation_small_n_and_monte_carlo_determinism(self) -> None:
        # Exact 2^8 = 256: all 8 diffs positive -> 2 extreme out of 256
        a8 = [1.0] * 8
        b8 = [0.0] * 8
        p_exact = paired_permutation_pvalue(a8, b8)
        self.assertAlmostEqual(p_exact, 2.0 / 256.0, places=6)

        # All-zero diffs -> 1.0
        self.assertEqual(paired_permutation_pvalue([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]), 1.0)

        # n > 12 Monte-Carlo determinism
        a16 = [1.0] * 14 + [0.0, 0.0]
        b16 = [0.0] * 16
        p1 = paired_permutation_pvalue(a16, b16, n_perm=4000, seed=99)
        p2 = paired_permutation_pvalue(a16, b16, n_perm=4000, seed=99)
        self.assertEqual(p1, p2)
        self.assertLess(p1, 0.01)

    def test_permutation_scale_invariant_tie_tolerance_on_large_magnitudes(self) -> None:
        # Exact mathematical diffs: [100000.1, 100000.2, -200000.3, 100000.0]
        # Sum = 100000.0, but IEEE-754 gives 100000.00000000001 vs 99999.99999999999
        # (~2.91e-11 > 1e-12) on sign-flipped tie permutations; exact p-value is 16/16 = 1.0
        # (absolute eps=1e-12 would wrongly return 14/16 = 0.875).
        a = [100000.1, 100000.2, 0.0, 100000.0]
        b = [0.0, 0.0, 200000.3, 0.0]
        self.assertEqual(paired_permutation_pvalue(a, b), 1.0)


class TestEvolverFixesAndParallelism(unittest.TestCase):
    def test_parse_meta_patch_fenced_files_precedence(self) -> None:
        response = (
            "Preliminary note:\n"
            "```json\n"
            '{"step": 1, "note": "diagnosing"}\n'
            "```\n"
            "Final patch:\n"
            "```json\n"
            '{"rationale": "real patch", "target_files": ["prompt_rules.md"], "files": {"prompt_rules.md": "Rule 1\\n"}}\n'
            "```\n"
        )
        parsed, err = parse_meta_patch(response)
        self.assertIsNone(err)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertIn("files", parsed)
        self.assertEqual(parsed["rationale"], "real patch")

    def test_non_success_custom_meta_status_rejected_and_meta_timeout_propagated(self) -> None:
        repo_root = find_repo_root()
        seen_meta_timeouts: list[int] = []
        seen_task_timeouts: list[int] = []

        class CustomStatusDriver(MockDriver):
            def run_task(self, workspace_dir, prompt, model, timeout_sec, env, task_id, harness):
                seen_task_timeouts.append(timeout_sec)
                return super().run_task(workspace_dir, prompt, model, timeout_sec, env, task_id, harness)

            def run_meta(self, work_dir, prompt, model, timeout_sec, round_index, current_harness):
                seen_meta_timeouts.append(timeout_sec)
                return DriverOutput(
                    status="PARTIAL_FAILURE",
                    exit_code=0,
                    response='{"files": {"prompt_rules.md": "ignored"}}',
                    duration_seconds=0.01,
                    num_turns=1,
                    input_tokens=100,
                    output_tokens=20,
                    thinking_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=120,
                    error_excerpt="custom non-success status",
                )

        with tempfile.TemporaryDirectory(prefix="rsilab_meta_guard_") as td:
            summary = run_evolution(
                repo_root=repo_root,
                driver=CustomStatusDriver(),
                out_dir=Path(td) / "exp",
                suite="hard",
                max_rounds=1,
                repeats=1,
                task_timeout_sec=185,
                meta_timeout_sec=245,
            )
            self.assertEqual(summary.rounds_proposed, 1)
            self.assertEqual(summary.rounds_accepted, 0)
            self.assertFalse(summary.rounds[0]["patch_valid"])
            self.assertTrue(any("PARTIAL_FAILURE" in e for e in summary.rounds[0]["patch_errors"]))
            self.assertEqual(seen_meta_timeouts, [245])
            self.assertTrue(all(t == 185 for t in seen_task_timeouts))

    def test_cli_defaults_for_gate_mode_timeouts_and_parallel_bounds(self) -> None:
        parser = build_parser()
        ev = parser.parse_args(["evolve"])
        self.assertEqual(ev.gate_mode, "pareto")
        self.assertEqual(ev.min_efficiency_gain, 0.15)
        self.assertEqual(ev.task_timeout, 180)
        self.assertEqual(ev.meta_timeout, 240)
        self.assertEqual(ev.suite, "standard")
        self.assertEqual(ev.parallel, 1)

        with self.assertRaises(ValueError):
            validate_parallel(0)
        with self.assertRaises(ValueError):
            validate_parallel(9)

    def test_parallel_evaluate_split_deterministic_order_and_isolated_markers(self) -> None:
        repo_root = find_repo_root()
        tasks = load_tasks(repo_root, split="train", suite="hard")
        h0 = load_harness(repo_root / "harnesses" / "textbook_baseline")

        lock = threading.Lock()
        seen_markers: list[str] = []
        seen_workspaces: list[str] = []

        class RecordingDriver(MockDriver):
            def run_task(self, workspace_dir, prompt, model, timeout_sec, env, task_id, harness):
                # Deliberate staggered sleep so tasks finish out of order under ThreadPoolExecutor
                if task_id.endswith("vcs"):
                    time.sleep(0.03)
                marker = env["RSILAB_WRAPPER_MARKER"]
                with lock:
                    seen_markers.append(marker)
                    seen_workspaces.append(str(workspace_dir))
                return super().run_task(workspace_dir, prompt, model, timeout_sec, env, task_id, harness)

        results = evaluate_split(
            tasks=tasks,
            harness=h0,
            driver=RecordingDriver(),
            exec_model="gemini-4-carbon-low",
            repeats=2,
            task_timeout_sec=30,
            repo_root=repo_root,
            parallel=2,
        )
        expected_order = sorted((t.task_id, r) for t in tasks for r in range(2))
        actual_order = [(r.task_id, r.repeat_index) for r in results]
        self.assertEqual(actual_order, expected_order)
        self.assertEqual(len(seen_markers), len(expected_order))
        self.assertEqual(len(set(seen_markers)), len(expected_order), "Wrapper markers must be unique per attempt")
        self.assertEqual(len(set(seen_workspaces)), len(expected_order), "Workspaces must be unique per attempt")
        self.assertTrue(all(r.tool_wrapper_invoked for r in results))


class TestAblationAndPaperTables(unittest.TestCase):
    def test_ablate_and_paper_tables_end_to_end_mock(self) -> None:
        repo_root = find_repo_root()
        with tempfile.TemporaryDirectory(prefix="rsilab_ablate_paper_") as td:
            root = Path(td)
            exp1 = root / "exp_carbon"
            exp2 = root / "exp_neon"
            ab_dir = root / "ablation"
            paper_dir = root / "paper"

            run_evolution(
                repo_root=repo_root,
                driver=MockDriver(),
                out_dir=exp1,
                exec_model="gemini-4-carbon-low",
                suite="hard",
                gate_mode="pareto",
                max_rounds=3,
                repeats=2,
                parallel=2,
            )
            run_evolution(
                repo_root=repo_root,
                driver=MockDriver(),
                out_dir=exp2,
                exec_model="gemini-4-neon-low",
                suite="standard",
                gate_mode="pareto",
                max_rounds=3,
                repeats=1,
                parallel=2,
            )

            # Run 3-way causal ablation via CLI
            rc_ab = cli_main(
                [
                    "ablate",
                    "--seed-harness", str(repo_root / "harnesses" / "h0_minimal"),
                    "--evolved-harness", str(exp1 / "h_final"),
                    "--textbook-harness", str(repo_root / "harnesses" / "textbook_baseline"),
                    "--suite", "hard",
                    "--split", "heldout",
                    "--driver", "mock",
                    "--repeats", "2",
                    "--parallel", "2",
                    "--out", str(ab_dir),
                ]
            )
            self.assertEqual(rc_ab, 0)

            # Verify 3 single-surface harnesses materialized cleanly with exact surface isolation
            seed_h = load_harness(repo_root / "harnesses" / "h0_minimal")
            evolved_h = load_harness(exp1 / "h_final")
            h_tool = load_harness(ab_dir / "harnesses" / "ablation_tool_only")
            h_sess = load_harness(ab_dir / "harnesses" / "ablation_session_only")
            h_rules = load_harness(ab_dir / "harnesses" / "ablation_rules_only")

            self.assertEqual(h_tool.files["coding_session.md"], seed_h.files["coding_session.md"])
            self.assertEqual(h_tool.files["prompt_rules.md"], seed_h.files["prompt_rules.md"])
            self.assertEqual(h_tool.files["tool_wrapper.py"], evolved_h.files["tool_wrapper.py"])

            self.assertEqual(h_sess.files["coding_session.md"], evolved_h.files["coding_session.md"])
            self.assertEqual(h_sess.files["prompt_rules.md"], seed_h.files["prompt_rules.md"])
            self.assertEqual(h_sess.files["tool_wrapper.py"], seed_h.files["tool_wrapper.py"])

            self.assertEqual(h_rules.files["coding_session.md"], seed_h.files["coding_session.md"])
            self.assertEqual(h_rules.files["prompt_rules.md"], evolved_h.files["prompt_rules.md"])
            self.assertEqual(h_rules.files["tool_wrapper.py"], seed_h.files["tool_wrapper.py"])

            # Verify ablation artifacts
            ab_sum = json.loads((ab_dir / "ablation_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(set(ab_sum["variants"].keys()), set(ABLATION_ORDER))
            self.assertTrue((ab_dir / "ablation_report.md").is_file())
            with (ab_dir / "ablation_table.csv").open("r", encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual([r["variant"] for r in csv_rows], list(ABLATION_ORDER))

            # Run paper-tables aggregator via CLI
            rc_pt = cli_main(
                [
                    "paper-tables",
                    "--exp-dirs", str(exp1), str(exp2),
                    "--ablation-dirs", str(ab_dir),
                    "--out", str(paper_dir),
                ]
            )
            self.assertEqual(rc_pt, 0)
            self.assertTrue((paper_dir / "paper_tables.md").is_file())
            self.assertTrue((paper_dir / "paper_main_results.csv").is_file())
            self.assertTrue((paper_dir / "paper_summary.json").is_file())

            md = (paper_dir / "paper_tables.md").read_text(encoding="utf-8")
            self.assertIn("Table 1: Multi-Model Main Results", md)
            self.assertIn("Table 2: Human Checklist Tax", md)
            self.assertIn("Table 3: Pareto Gain", md)
            self.assertIn("Table 4: 3-Way Causal Ablation", md)
            self.assertIn("gemini-4-carbon-low", md)
            self.assertIn("gemini-4-neon-low", md)

            with (paper_dir / "paper_main_results.csv").open("r", encoding="utf-8") as fh:
                main_csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(main_csv_rows), 2)


class TestMetaSteeringAndConstraints(unittest.TestCase):
    def test_build_meta_prompt_discloses_forbidden_imports_and_shell_false(self) -> None:
        h0 = _make_harness("h0_minimal")
        feedback = {"split": "train", "train_mean_score": 0.5, "passed_tasks": [], "failed_tasks": ["ht01_mini_vcs"]}
        prompt = build_meta_prompt(feedback, h0, round_index=1)
        self.assertIn("importlib", prompt)
        self.assertIn("shell=False", prompt)
        for mod in FORBIDDEN_WRAPPER_IMPORTS:
            self.assertIn(mod, prompt, f"Expected forbidden wrapper import {mod!r} disclosed in meta prompt")

    def test_prior_rounds_feedback_truncation_steering_and_heldout_isolation(self) -> None:
        h0 = _make_harness("h0_minimal")
        heldout_ids = {"hh01_mini_buildsys", "hh02_mini_http_router"}
        long_rationale = "R" * 350

        rec_ast = RoundRecord(
            round_index=1,
            parent_harness_name="h0_minimal",
            candidate_harness_name="h_r1",
            rationale=long_rationale,
            target_files=["tool_wrapper.py"],
            patch_valid=False,
            patch_errors=["tool_wrapper.py imports forbidden module 'importlib'"],
            unified_diff="",
            meta_tokens=500,
            meta_duration_seconds=1.0,
            train_results=[],
            gate_decision=None,
            promoted=False,
        )
        summary_ast = summarize_round_for_meta(rec_ast, heldout_ids)
        self.assertFalse(summary_ast["patch_valid"])
        self.assertIn("tool_wrapper.py imports forbidden module 'importlib'", summary_ast["patch_errors"])
        self.assertLessEqual(len(summary_ast["rationale"]), 240)
        self.assertTrue(summary_ast["rationale"].endswith("..."))

        gd_veto = GateDecision(
            accepted=False,
            reasons=["Zero-regression veto triggered on previously passing tasks: ht01_mini_vcs"],
            current_mean=0.75,
            candidate_mean=0.75,
            delta=0.0,
            improved_tasks=["ht02_mini_orm"],
            regressed_tasks=["ht01_mini_vcs"],
            unchanged_tasks=[],
            causal_activation_rate=1.0,
            newly_passing_wrapper_rate=1.0,
            tool_wrapper_modified=False,
            token_delta_pct=-12.5,
            duration_delta_pct=-5.0,
            acceptance_type="rejected",
            gate_mode="pareto",
        )
        rec_veto = RoundRecord(
            round_index=2,
            parent_harness_name="h0_minimal",
            candidate_harness_name="h_r2",
            rationale="Aggressive edit",
            target_files=["coding_session.md"],
            patch_valid=True,
            patch_errors=[],
            unified_diff="",
            meta_tokens=500,
            meta_duration_seconds=1.0,
            train_results=[],
            gate_decision=gd_veto,
            promoted=False,
        )
        summary_veto = summarize_round_for_meta(rec_veto, heldout_ids)
        self.assertEqual(summary_veto["regressed_tasks"], ["ht01_mini_vcs"])
        self.assertEqual(summary_veto["improved_tasks"], ["ht02_mini_orm"])
        self.assertEqual(summary_veto["token_delta_pct"], -12.5)
        self.assertEqual(summary_veto["duration_delta_pct"], -5.0)

        prompt = build_meta_prompt(
            {"split": "train", "train_mean_score": 0.75},
            h0,
            round_index=3,
            prior_rounds=[summary_ast, summary_veto],
            known_heldout_ids=heldout_ids,
        )
        self.assertIn("Prior Round Gate & Validation Feedback (Do NOT repeat rejected errors)", prompt)
        self.assertIn("tool_wrapper.py imports forbidden module 'importlib'", prompt)
        self.assertIn("ht01_mini_vcs", prompt)

        # Held-out isolation: reject leaks in regressed_tasks, improved_tasks, reasons, patch_errors, and rationale
        leaked_cases = [
            ("regressed_tasks", {**summary_veto, "regressed_tasks": ["hh01_mini_buildsys"]}),
            ("improved_tasks", {**summary_veto, "improved_tasks": ["hh02_mini_http_router"]}),
            ("reasons_text", {**summary_veto, "reasons": ["Regression on hh01_mini_buildsys detected"]}),
            ("patch_errors_text", {**summary_ast, "patch_errors": ["Referenced hh02_mini_http_router in wrapper"]}),
            ("rationale_text", {**summary_veto, "rationale": "Fix edge case for hh01_mini_buildsys"}),
        ]
        for label, bad_entry in leaked_cases:
            with self.subTest(leak_field=label):
                with self.assertRaises(ValueError):
                    assert_prior_rounds_train_only([bad_entry], heldout_ids)
                with self.assertRaises(ValueError):
                    build_meta_prompt(
                        {"split": "train"},
                        h0,
                        round_index=3,
                        prior_rounds=[bad_entry],
                        known_heldout_ids=heldout_ids,
                    )

    def test_run_evolution_passes_prior_round_ast_and_veto_feedback_to_next_round(self) -> None:
        repo_root = find_repo_root()
        seen_meta_prompts: list[str] = []

        class SteeringCheckDriver(MockDriver):
            def run_meta(self, work_dir, prompt, model, timeout_sec, round_index, current_harness):
                seen_meta_prompts.append(prompt)
                if round_index == 1:
                    # Deliberately violate AST rule with importlib
                    resp = json.dumps(
                        {
                            "rationale": "Round 1 bad wrapper " + ("x" * 300),
                            "target_files": ["tool_wrapper.py"],
                            "files": {"tool_wrapper.py": "import importlib\ndef main(): return 0\n"},
                        }
                    )
                    return DriverOutput(
                        status="SUCCESS",
                        exit_code=0,
                        response=resp,
                        duration_seconds=0.01,
                        num_turns=1,
                        input_tokens=300,
                        output_tokens=50,
                        thinking_tokens=0,
                        cache_read_tokens=0,
                        total_tokens=350,
                    )
                if round_index == 2:
                    # Deliberately trigger Zero-Regression Veto on ht01_mini_vcs
                    resp = json.dumps(
                        {
                            "rationale": "Round 2 regressive shortcut",
                            "target_files": ["coding_session.md"],
                            "files": {
                                "coding_session.md": "Read spec.md and overwrite_blindly for speed.\n",
                            },
                        }
                    )
                    return DriverOutput(
                        status="SUCCESS",
                        exit_code=0,
                        response=resp,
                        duration_seconds=0.01,
                        num_turns=1,
                        input_tokens=300,
                        output_tokens=50,
                        thinking_tokens=0,
                        cache_read_tokens=0,
                        total_tokens=350,
                    )
                return super().run_meta(work_dir, prompt, model, timeout_sec, round_index, current_harness)

        with tempfile.TemporaryDirectory(prefix="rsilab_steering_") as td:
            run_evolution(
                repo_root=repo_root,
                driver=SteeringCheckDriver(),
                out_dir=Path(td) / "exp",
                suite="hard",
                gate_mode="pareto",
                max_rounds=3,
                repeats=1,
            )

        self.assertEqual(len(seen_meta_prompts), 3)
        self.assertNotIn("Prior Round Gate & Validation Feedback", seen_meta_prompts[0])
        self.assertIn("Prior Round Gate & Validation Feedback (Do NOT repeat rejected errors)", seen_meta_prompts[1])
        self.assertIn("imports forbidden module 'importlib'", seen_meta_prompts[1])
        self.assertIn("Prior Round Gate & Validation Feedback (Do NOT repeat rejected errors)", seen_meta_prompts[2])
        self.assertIn("imports forbidden module 'importlib'", seen_meta_prompts[2])
        self.assertIn("ht01_mini_vcs", seen_meta_prompts[2])


if __name__ == "__main__":
    unittest.main()
