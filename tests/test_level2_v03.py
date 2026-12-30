"""Unit tests for agy-rsi-lab v0.3 Level 2 Wave 1A upgrades and hard_heldout_v2 tasks hh09..hh14."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from rsilab.ablation import parse_variants_arg, run_ablation
from rsilab.cli import main as cli_main
from rsilab.drivers import DriverOutput, MockDriver
from rsilab.evolver import META_STATIC_PREFIX, build_meta_prompt, run_evolution
from rsilab.gate import assert_prior_rounds_train_only
from rsilab.harness import compute_harness_hash, load_harness
from rsilab.models import HarnessSnapshot
from rsilab.paper_tables import aggregate_paper_tables
from rsilab.stats import cliffs_delta, holm_bonferroni, paired_permutation_pvalue
from rsilab.tasks import find_repo_root, load_tasks, materialize_workspace, run_hidden_verify

WAVE1_V2_IDS = {
    "hh09_backup_snapshot",
    "hh10_task_runner_dag",
    "hh11_env_secret_vault",
    "hh12_btree_index",
    "hh13_circuit_breaker",
    "hh14_graph_shortest_path",
    "hh15_cron_tz_scheduler",
    "hh16_decimal_invoice",
    "hh17_rate_quota_engine",
    "hh18_safe_yaml_subset",
    "hh19_url_policy_guard",
    "hh20_tar_extract_guard",
}


def _make_harness(name: str = "h0_minimal") -> HarnessSnapshot:
    files = {
        "coding_session.md": "Read spec.md and verify.",
        "prompt_rules.md": "Use stdlib only.",
        "tool_wrapper.py": "def main() -> int:\n    return 0\n",
    }
    return HarnessSnapshot(
        name=name,
        harness_dir=f"/virtual/{name}",
        files=files,
        content_hash=compute_harness_hash(files),
        meta={"name": name},
        prompt_chars=len(files["coding_session.md"]) + len(files["prompt_rules.md"]),
    )


class TestMetaReadOnlyHardeningAndWindow(unittest.TestCase):
    def test_meta_static_prefix_states_read_only_no_tools(self) -> None:
        low = META_STATIC_PREFIX.lower()
        self.assertIn("read-only", low)
        self.assertIn("bash", low)
        self.assertIn("json", low)

    def test_prior_rounds_trailing_window_caps_at_max_prior_rounds(self) -> None:
        h0 = _make_harness()
        prior = [
            {
                "round_index": i,
                "patch_valid": True,
                "patch_errors": [],
                "accepted": False,
                "acceptance_type": "rejected",
                "reasons": [f"round_marker_{i:02d}"],
                "regressed_tasks": [],
                "improved_tasks": [],
                "token_delta_pct": 0.0,
                "duration_delta_pct": 0.0,
                "rationale": f"rationale_{i:02d}",
            }
            for i in range(1, 10)
        ]
        prompt = build_meta_prompt(
            {"split": "train", "train_mean_score": 0.5},
            h0,
            round_index=10,
            prior_rounds=prior,
            known_heldout_ids={"hh09_backup_snapshot"},
            max_prior_rounds=6,
        )
        # Rounds 1..3 truncated; rounds 4..9 retained
        for old_i in (1, 2, 3):
            self.assertNotIn(f"round_marker_{old_i:02d}", prompt)
        for kept_i in range(4, 10):
            self.assertIn(f"round_marker_{kept_i:02d}", prompt)

    def test_denied_actions_triggers_single_bounded_retry_and_persists_prompts(self) -> None:
        repo_root = find_repo_root()
        seen_prompts: list[str] = []

        class DeniedOnceDriver(MockDriver):
            def __init__(self) -> None:
                super().__init__()
                self.meta_calls_by_round: dict[int, int] = {}

            def run_meta(self, work_dir, prompt, model, timeout_sec, round_index, current_harness):
                seen_prompts.append(prompt)
                count = self.meta_calls_by_round.get(round_index, 0) + 1
                self.meta_calls_by_round[round_index] = count
                if round_index == 1 and count == 1:
                    return DriverOutput(
                        status="DRIVER_ERROR",
                        exit_code=0,
                        response="",
                        duration_seconds=0.05,
                        num_turns=1,
                        input_tokens=400,
                        output_tokens=20,
                        thinking_tokens=0,
                        cache_read_tokens=0,
                        total_tokens=420,
                        error_excerpt='denied_actions=[{"action":"command","display_name":"Bash"}]',
                    )
                if round_index == 2:
                    # Both initial and retry fail with denied_actions -> verify bounded at 1 retry!
                    return DriverOutput(
                        status="DRIVER_ERROR",
                        exit_code=0,
                        response="",
                        duration_seconds=0.04,
                        num_turns=1,
                        input_tokens=300,
                        output_tokens=10,
                        thinking_tokens=0,
                        cache_read_tokens=0,
                        total_tokens=310,
                        error_excerpt='denied_actions=[{"action":"command","display_name":"Bash"}]',
                    )
                return super().run_meta(work_dir, prompt, model, timeout_sec, round_index, current_harness)

        drv = DeniedOnceDriver()
        with tempfile.TemporaryDirectory(prefix="rsilab_retry_test_") as td:
            exp_dir = Path(td) / "exp"
            summary = run_evolution(
                repo_root=repo_root,
                driver=drv,
                out_dir=exp_dir,
                suite="hard",
                gate_mode="pareto",
                max_rounds=2,
                repeats=1,
            )
            self.assertEqual(drv.meta_calls_by_round[1], 2)
            self.assertEqual(drv.meta_calls_by_round[2], 2)
            r1, r2 = summary.rounds
            self.assertTrue(r1["meta_retry_attempted"])
            self.assertTrue(r1["meta_retry_succeeded"])
            self.assertTrue(r1["patch_valid"])
            self.assertTrue(r2["meta_retry_attempted"])
            self.assertFalse(r2["meta_retry_succeeded"])
            self.assertFalse(r2["patch_valid"])

            # Prompt files persisted on disk for both initial & retry
            p1 = exp_dir / "rounds" / "round_1" / "meta_prompt.txt"
            p1_retry = exp_dir / "rounds" / "round_1" / "meta_prompt_retry.txt"
            p2 = exp_dir / "rounds" / "round_2" / "meta_prompt.txt"
            p2_retry = exp_dir / "rounds" / "round_2" / "meta_prompt_retry.txt"
            self.assertTrue(p1.is_file())
            self.assertTrue(p1_retry.is_file())
            self.assertTrue(p2.is_file())
            self.assertTrue(p2_retry.is_file())
            self.assertIn("CRITICAL: Read-only mode", p1_retry.read_text(encoding="utf-8"))
            self.assertIn("do NOT invoke Bash or any tool", seen_prompts[1])


class TestStatsAndGateV03(unittest.TestCase):
    def test_catastrophic_cancellation_1e5_tie_vector(self) -> None:
        # diffs = [1e5 + 0.1, 1e5 + 0.2, -2e5 - 0.3, 0.001] -> exact sum = 0.001
        # Every sign-flip produces |stat| >= 0.001 (ties on 4 sign combos, larger on 12) => p == 1.0
        a = [1e5 + 0.1, 1e5 + 0.2, 0.0, 0.001]
        b = [0.0, 0.0, 2e5 + 0.3, 0.0]
        self.assertEqual(paired_permutation_pvalue(a, b), 1.0)

    def test_cliffs_delta_and_holm_bonferroni(self) -> None:
        self.assertEqual(cliffs_delta([], [1.0, 2.0]), 0.0)
        self.assertEqual(cliffs_delta([1.0, 2.0], []), 0.0)
        self.assertEqual(cliffs_delta([5.0, 6.0], [1.0, 2.0]), 1.0)
        self.assertEqual(cliffs_delta([1.0, 2.0], [5.0, 6.0]), -1.0)
        self.assertEqual(cliffs_delta([1.0, 2.0], [1.0, 2.0]), 0.0)
        self.assertAlmostEqual(cliffs_delta([1.0, 3.0], [2.0, 2.0]), 0.0, places=6)

        self.assertEqual(holm_bonferroni([]), [])
        # Example: raw [0.01, 0.04, 0.03, 0.20]
        # sorted: 0.01*4=0.04, 0.03*3=0.09, 0.04*2=0.08 -> monotone max=0.09, 0.20*1=0.20
        adj = holm_bonferroni([0.01, 0.04, 0.03, 0.20])
        self.assertEqual(adj, [0.04, 0.09, 0.09, 0.2])
        # Clamping to [0, 1]
        self.assertEqual(holm_bonferroni([0.6, 0.8]), [1.0, 1.0])

    def test_gate_case_insensitive_identifier_boundary_leak_guard(self) -> None:
        heldout = {"h01", "hh09_backup_snapshot"}

        # MUST NOT false-positive on short heldout ID appearing as substring inside longer train ID
        clean_prior = [
            {
                "round_index": 1,
                "regressed_tasks": ["h01_train_extra"],
                "improved_tasks": ["prefix_h01_suffix"],
                "reasons": ["Checked h01_train_extra and myh01task cleanly"],
                "rationale": "Optimized general workflow for h01_train_extra",
            }
        ]
        assert_prior_rounds_train_only(clean_prior, heldout)

        # MUST catch uppercase held-out ID in structured list and in free text
        for bad_entry in (
            {"regressed_tasks": ["HH09_BACKUP_SNAPSHOT"], "improved_tasks": [], "reasons": []},
            {"regressed_tasks": [], "improved_tasks": ["H01"], "reasons": []},
            {"regressed_tasks": [], "improved_tasks": [], "reasons": ["Mentioned HH09_BACKUP_SNAPSHOT!"]},
            {"regressed_tasks": [], "improved_tasks": [], "rationale": "Tuning for (H01) edge case"},
        ):
            with self.subTest(entry=bad_entry):
                with self.assertRaises(ValueError):
                    assert_prior_rounds_train_only([bad_entry], heldout)


class TestSuitesAndAblationVariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = find_repo_root()

    def test_suite_hard_exact_16_hard_v2_28_balanced_and_all_44_zero_overlap(self) -> None:
        std_all = load_tasks(self.repo_root, split="all", suite="standard")
        hard_tr = load_tasks(self.repo_root, split="train", suite="hard")
        hard_ho = load_tasks(self.repo_root, split="heldout", suite="hard")
        hv2_tr = load_tasks(self.repo_root, split="train", suite="hard_v2")
        hv2_ho = load_tasks(self.repo_root, split="heldout", suite="hard_v2")
        hv2_all = load_tasks(self.repo_root, split="all", suite="hard_v2")
        all_tasks = load_tasks(self.repo_root, split="all", suite="all")

        self.assertEqual(len(std_all), 16)
        self.assertEqual(len(hard_tr), 8)
        self.assertEqual(len(hard_ho), 8)
        self.assertEqual(len(hv2_tr), 8)
        self.assertEqual(len(hv2_ho), 20)
        self.assertEqual(len(hv2_all), 28)
        self.assertEqual(len(all_tasks), 44)

        all_ids = [t.task_id for t in all_tasks]
        self.assertEqual(len(all_ids), len(set(all_ids)), "Duplicate task IDs across 44-task catalog")

        std_ids = {t.task_id for t in std_all}
        hv2_tr_ids = {t.task_id for t in hv2_tr}
        hv2_ho_ids = {t.task_id for t in hv2_ho}
        self.assertEqual(hv2_ho_ids & std_ids, set())
        self.assertEqual(hv2_ho_ids & hv2_tr_ids, set())
        self.assertTrue(WAVE1_V2_IDS.issubset(hv2_ho_ids))

        # Balanced 4 families x 5 held-out tasks = 20 in hard_v2
        fam_counts = Counter(t.family for t in hv2_ho)
        self.assertEqual(
            set(fam_counts.keys()),
            {"cli_final_state", "debug_refactor", "spec_edge_cases", "parsing_security"},
        )
        for fam, cnt in fam_counts.items():
            self.assertEqual(cnt, 5, f"Expected 5 held-out tasks in family {fam}, got {cnt}")

    def test_new_hh09_to_hh20_smoke_tests_and_verifier_latency(self) -> None:
        v2_tasks = [
            t for t in load_tasks(self.repo_root, split="heldout", suite="hard_v2")
            if t.task_id in WAVE1_V2_IDS
        ]
        self.assertEqual(len(v2_tasks), 12)
        ref_root = self.repo_root / "tests" / "reference_solutions"
        tb = load_harness(self.repo_root / "harnesses" / "textbook_baseline")

        for task in v2_tasks:
            with self.subTest(task_id=task.task_id):
                self.assertIn(
                    task.family,
                    {"cli_final_state", "debug_refactor", "spec_edge_cases", "parsing_security"},
                )
                with tempfile.TemporaryDirectory(prefix=f"v2_smoke_{task.task_id}_") as td:
                    ws, marker = materialize_workspace(task, tb, Path(td))
                    self.assertFalse((ws / "hidden_verify.py").exists())
                    self.assertFalse(marker.resolve().is_relative_to(ws.resolve()))

                    # Starter MUST FAIL hidden_verify.py
                    s_grade = run_hidden_verify(task, ws, repo_root=self.repo_root)
                    self.assertFalse(s_grade["passed"], f"Starter unexpectedly passed for {task.task_id}")

                    # Overlay reference solution -> smoke tests & hidden_verify MUST PASS fast with >= 14 assertions
                    ref_dir = ref_root / task.task_id
                    for src in ref_dir.iterdir():
                        if src.name == "__pycache__":
                            continue
                        shutil.copy2(src, ws / src.name)

                    smoke = subprocess.run(
                        [sys.executable, "-m", "unittest", "discover", "-s", str(ws), "-p", "test_*.py"],
                        cwd=str(ws),
                        capture_output=True,
                        text=True,
                        timeout=10,
                        check=False,
                    )
                    self.assertEqual(smoke.returncode, 0, f"Smoke test failed on ref for {task.task_id}: {smoke.stderr}")

                    t0 = time.monotonic()
                    r_grade = run_hidden_verify(task, ws, repo_root=self.repo_root)
                    elapsed = time.monotonic() - t0
                    self.assertTrue(r_grade["passed"], f"Ref verifier failed for {task.task_id}: {r_grade}")
                    self.assertGreaterEqual(r_grade["assertions_total"], 14, f"{task.task_id} needs >= 14 assertions")
                    self.assertEqual(r_grade["assertions_passed"], r_grade["assertions_total"])
                    self.assertLess(elapsed, 2.0, f"Verifier too slow for {task.task_id}: {elapsed:.2f}s")

    def test_ablate_variants_subset_and_invalid_variant_rejection(self) -> None:
        with self.assertRaises(ValueError):
            parse_variants_arg("seed,not_a_real_variant")
        with self.assertRaises(ValueError):
            parse_variants_arg("")

        with tempfile.TemporaryDirectory(prefix="rsilab_var_subset_") as td:
            root = Path(td)
            # Invalid CLI flag exits non-zero (SystemExit(2))
            with self.assertRaises(SystemExit) as ctx:
                cli_main(
                    [
                        "ablate",
                        "--seed-harness", str(self.repo_root / "harnesses" / "h0_minimal"),
                        "--evolved-harness", str(self.repo_root / "harnesses" / "textbook_baseline"),
                        "--textbook-harness", str(self.repo_root / "harnesses" / "textbook_baseline"),
                        "--variants", "seed,bogus_variant",
                        "--out", str(root / "bad_ab"),
                    ]
                )
            self.assertNotEqual(ctx.exception.code, 0)

            # Valid subset omitting textbook_baseline succeeds cleanly and populates cliffs_delta + p_holm
            ab_dir = root / "sub_ab"
            summary = run_ablation(
                repo_root=self.repo_root,
                seed_harness_dir=self.repo_root / "harnesses" / "h0_minimal",
                evolved_harness_dir=self.repo_root / "harnesses" / "textbook_baseline",
                textbook_harness_dir=self.repo_root / "harnesses" / "textbook_baseline",
                out_dir=ab_dir,
                driver=MockDriver(),
                suite="hard_v2",
                split="heldout",
                repeats=1,
                parallel=2,
                variants="seed,ablation_session_only,evolved",
            )
            self.assertEqual(summary["n_tasks"], 20)
            self.assertEqual(summary["selected_variants"], ["seed", "ablation_session_only", "evolved"])
            self.assertEqual(set(summary["variants"].keys()), {"seed", "ablation_session_only", "evolved"})
            ev_vs_seed = summary["variants"]["evolved"]["vs_seed"]
            self.assertIsNotNone(ev_vs_seed)
            self.assertIn("cliffs_delta", ev_vs_seed["accuracy"])
            self.assertIn("p_holm", ev_vs_seed["accuracy"])
            self.assertIsNone(summary["variants"]["evolved"]["vs_textbook"])

            report_md = (ab_dir / "ablation_report.md").read_text(encoding="utf-8")
            self.assertIn("p_holm", report_md)
            with (ab_dir / "ablation_table.csv").open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["variant"] for r in rows], ["seed", "ablation_session_only", "evolved"])


class TestLatexTablesSvgAndValidator(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = find_repo_root()
        cls.validator = cls.repo_root / "scripts" / "validate_latex.py"

    def test_paper_tables_emits_valid_booktabs_latex_and_svgs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rsilab_latex_svg_") as td:
            root = Path(td)
            evo_dir = root / "evo"
            abl_dir = root / "abl"
            paper_dir = root / "paper"

            run_evolution(
                repo_root=self.repo_root,
                driver=MockDriver(),
                out_dir=evo_dir,
                suite="hard_v2",
                gate_mode="pareto",
                max_rounds=2,
                repeats=1,
                parallel=2,
            )
            run_ablation(
                repo_root=self.repo_root,
                seed_harness_dir=self.repo_root / "harnesses" / "h0_minimal",
                evolved_harness_dir=evo_dir / "h_final",
                textbook_harness_dir=self.repo_root / "harnesses" / "textbook_baseline",
                out_dir=abl_dir,
                driver=MockDriver(),
                suite="hard_v2",
                split="heldout",
                repeats=1,
                parallel=2,
                variants="seed,textbook_baseline,ablation_session_only,evolved",
            )
            aggregate_paper_tables(
                exp_dirs=[evo_dir],
                ablation_dirs=[abl_dir],
                out_dir=paper_dir,
            )

            expected_tex = [
                "table1_main.tex",
                "table2_checklist_tax.tex",
                "table3_pareto.tex",
                "table4_ablation.tex",
            ]
            for name in expected_tex:
                tex_path = paper_dir / "latex" / name
                self.assertTrue(tex_path.is_file(), f"Missing {tex_path}")
                content = tex_path.read_text(encoding="utf-8")
                self.assertIn(r"\toprule", content)
                self.assertIn(r"\bottomrule", content)
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(self.validator),
                        str(tex_path),
                        "--summary",
                        str(paper_dir / "paper_summary.json"),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"validate_latex failed on {name}: {proc.stderr}")

            # Verify 2 pure-stdlib vector SVGs parse cleanly as XML
            for svg_name in ("fig1_checklist_tax.svg", "fig2_causal_ablation.svg"):
                svg_path = paper_dir / "figures" / svg_name
                self.assertTrue(svg_path.is_file(), f"Missing {svg_path}")
                tree = ET.fromstring(svg_path.read_text(encoding="utf-8"))
                self.assertTrue(tree.tag.endswith("svg"))

    def test_validate_latex_rejects_malformed_tex_cases(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rsilab_val_tex_") as td:
            root = Path(td)
            bib = root / "refs.bib"
            bib.write_text("@article{known2026,\n  title={Paper},\n  year={2026}\n}\n", encoding="utf-8")

            good_tex = root / "good.tex"
            good_tex.write_text(
                "% comment with _ and % is fine\n"
                r"\begin{table}[t]" "\n"
                r"\caption{Gain of 15.0\% on \texttt{hard\_v2} \cite{known2026}.}" "\n"
                r"\label{tab:good_1}" "\n"
                r"See Table~\ref{tab:good_1} and $x_{1} = y_{2}$." "\n"
                r"\end{table}" "\n",
                encoding="utf-8",
            )
            p_good = subprocess.run(
                [sys.executable, str(self.validator), str(good_tex), "--bib", str(bib)],
                capture_output=True, text=True, timeout=10, check=False,
            )
            self.assertEqual(p_good.returncode, 0, f"Valid tex failed: {p_good.stderr}")

            bad_cases = [
                ("unbalanced_brace", r"\begin{table}\caption{Oops\end{table}"),
                ("unbalanced_env", r"\begin{table}\begin{tabular}{l}A\end{table}"),
                ("missing_ref", r"\label{tab:a} See \ref{tab:missing}."),
                ("missing_cite", r"As shown in \cite{unknown2025}."),
                ("bare_percent", r"Accuracy rose by 12.5% overall."),
                ("bare_underscore", r"Suite hard_v2 results."),
                ("file_uri_leak", r"See file:///tmp/output.txt for logs."),
            ]
            for label, src in bad_cases:
                with self.subTest(case=label):
                    p = root / f"{label}.tex"
                    p.write_text(src + "\n", encoding="utf-8")
                    res = subprocess.run(
                        [sys.executable, str(self.validator), str(p), "--bib", str(bib)],
                        capture_output=True, text=True, timeout=10, check=False,
                    )
                    self.assertEqual(res.returncode, 1, f"Malformed tex ({label}) unexpectedly passed!")


if __name__ == "__main__":
    unittest.main()
