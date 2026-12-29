"""End-to-end 3-round mock evolution tests and AgyDriver CLI/JSON parser unit tests."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from rsilab.cli import build_parser
from rsilab.drivers import AgyDriver, MockDriver
from rsilab.evolver import parse_meta_patch, run_evolution
from rsilab.harness import load_harness
from rsilab.models import AttemptResult
from rsilab.report import compute_experiment_summary, format_comparison_table
from rsilab.tasks import evaluate_task, find_repo_root, load_tasks


class TestEvolveMockE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = find_repo_root()

    def test_full_three_round_mock_evolution_with_accept_veto_and_sealed_heldout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rsilab_e2e_") as td:
            exp_dir = Path(td) / "exp_mock"
            t0 = time.monotonic()
            summary = run_evolution(
                repo_root=self.repo_root,
                driver=MockDriver(),
                out_dir=exp_dir,
                max_rounds=3,
                repeats=1,
                task_timeout_sec=30,
                max_total_tokens=1_500_000,
            )
            elapsed = time.monotonic() - t0

            # Fast deterministic execution (relaxed under parallel host CPU load)
            self.assertLess(elapsed, 15.0, f"Mock E2E took too long: {elapsed:.2f}s")

            # Verify 3 rounds ran: Round 1 accepted, Round 2 vetoed (regression), Round 3 accepted
            self.assertEqual(summary.rounds_proposed, 3)
            self.assertEqual(summary.rounds_accepted, 2)
            self.assertEqual(summary.hfinal_name, "h_r3")
            self.assertFalse(summary.hfinal_reused_h0_heldout)

            r1, r2, r3 = summary.rounds
            self.assertTrue(r1["promoted"])
            self.assertFalse(r2["promoted"])
            self.assertIn("t01_semver_sorter", r2["gate_decision"]["regressed_tasks"])
            self.assertTrue(r3["promoted"])

            # Verify positive RSI lift on sealed held-out split and positive delta vs textbook
            self.assertGreater(summary.rsi_lift_pp, 0.0)
            self.assertGreater(summary.delta_vs_textbook_pp, 0.0)
            self.assertEqual(summary.hfinal_heldout_mean, 1.0)
            self.assertGreater(summary.textbook_heldout_mean, summary.h0_heldout_mean)

            # Verify artifacts exist and render cleanly
            summary_path = exp_dir / "summary.json"
            report_path = exp_dir / "report.md"
            self.assertTrue(summary_path.is_file())
            self.assertTrue(report_path.is_file())
            self.assertTrue((exp_dir / "h_final" / "tool_wrapper.py").is_file())

            # Verify sealed held-out tasks never appeared in any round's meta_feedback.json
            for round_idx in (1, 2, 3):
                fb_path = exp_dir / "rounds" / f"round_{round_idx}" / "meta_feedback.json"
                fb = json.loads(fb_path.read_text(encoding="utf-8"))
                self.assertEqual(fb["split"], "train")
                all_fb_ids = set(fb["passed_tasks"]) | set(fb["failed_tasks"])
                for tid in all_fb_ids:
                    self.assertTrue(tid.startswith("t"), f"Held-out task leaked into round {round_idx}: {tid}")

            report_text = report_path.read_text(encoding="utf-8")
            self.assertIn("RSI Lift", report_text)
            self.assertIn("Delta vs Textbook Baseline", report_text)
            self.assertIn("```diff", report_text)

            table = format_comparison_table(json.loads(summary_path.read_text(encoding="utf-8")))
            self.assertIn("RSI Lift", table)
            self.assertIn("textbook_baseline", table)

    def test_token_budget_circuit_breaker_stops_cleanly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rsilab_budget_") as td:
            exp_dir = Path(td) / "exp_budget"
            summary = run_evolution(
                repo_root=self.repo_root,
                driver=MockDriver(),
                out_dir=exp_dir,
                max_rounds=3,
                repeats=1,
                max_total_tokens=1,  # Trigger immediately after h0 train eval
            )
            self.assertEqual(summary.stopped_reason, "token_budget_exceeded")
            self.assertEqual(summary.rounds_proposed, 0)
            self.assertTrue(summary.hfinal_reused_h0_heldout)


class TestAgyDriverContract(unittest.TestCase):
    def test_command_builder_places_prompt_flag_strictly_last(self) -> None:
        driver = AgyDriver(agy_bin="agy")
        prompt = "Implement semver sorter"
        cmd_auto = driver.build_command(
            model="gemini-4-carbon-low",
            timeout_sec=150,
            prompt=prompt,
        )
        self.assertEqual(cmd_auto[0], "agy")
        self.assertIn("--sandbox", cmd_auto)
        self.assertIn("--disable-slash-commands", cmd_auto)
        self.assertEqual(cmd_auto[cmd_auto.index("--mode") + 1], "auto")
        self.assertEqual(cmd_auto[cmd_auto.index("--output-format") + 1], "json")
        self.assertEqual(cmd_auto[cmd_auto.index("--model") + 1], "gemini-4-carbon-low")
        self.assertEqual(cmd_auto[cmd_auto.index("--print-timeout") + 1], "150s")
        # CRITICAL: -p <prompt> MUST be the final two tokens and NEVER followed by --sandbox
        self.assertEqual(cmd_auto[-2:], ["-p", prompt])
        self.assertNotEqual(cmd_auto[cmd_auto.index("-p") + 1], "--sandbox")

        cmd_plan = driver.build_command(
            model="gemini-4-neon-high",
            timeout_sec=150,
            prompt=prompt,
            mode="plan",
        )
        self.assertEqual(cmd_plan[cmd_plan.index("--mode") + 1], "plan")
        self.assertEqual(cmd_plan[-2:], ["-p", prompt])

    def test_run_task_uses_auto_mode_and_run_meta_uses_plan_mode(self) -> None:
        driver = AgyDriver(agy_bin="agy")
        repo_root = find_repo_root()
        h0 = load_harness(repo_root / "harnesses" / "h0_minimal")
        ok_stdout = json.dumps(
            {
                "status": "SUCCESS",
                "response": "OK",
                "duration_seconds": 1.0,
                "num_turns": 1,
                "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            }
        )
        seen_cmds: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            seen_cmds.append(list(cmd))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=ok_stdout, stderr="")

        with tempfile.TemporaryDirectory() as td:
            with patch("rsilab.drivers.subprocess.run", side_effect=fake_run):
                driver.run_task(Path(td), "solve", "gemini-4-carbon-low", 150, {}, "t01_semver_sorter", h0)
                driver.run_meta(Path(td), "propose", "gemini-4-neon-high", 150, 1, h0)

        self.assertEqual(len(seen_cmds), 2)
        self.assertEqual(seen_cmds[0][seen_cmds[0].index("--mode") + 1], "auto")
        self.assertEqual(seen_cmds[1][seen_cmds[1].index("--mode") + 1], "plan")

    def test_status_normalization_denied_actions_timeout_and_generic_error(self) -> None:
        driver = AgyDriver(agy_bin="agy")
        repo_root = find_repo_root()
        h0 = load_harness(repo_root / "harnesses" / "h0_minimal")
        task = load_tasks(repo_root, split="train", task_id="t01_semver_sorter")[0]

        cases = [
            (
                "denied_actions_masks_success",
                0,
                json.dumps(
                    {
                        "status": "SUCCESS",
                        "response": "",
                        "duration_seconds": 5.0,
                        "num_turns": 1,
                        "denied_actions": [{"action": "command", "display_name": "Bash"}],
                        "usage": {"input_tokens": 500, "output_tokens": 10, "total_tokens": 510},
                    }
                ),
                "command permission auto-denied",
                "DRIVER_ERROR",
                "denied_actions",
            ),
            (
                "print_timeout_error_status",
                3,
                json.dumps(
                    {
                        "status": "ERROR",
                        "finished_reason": "print_timeout",
                        "error": "print timeout after 1m30s",
                        "duration_seconds": 90.0,
                        "num_turns": 4,
                        "usage": {"input_tokens": 1200, "output_tokens": 300, "total_tokens": 1500},
                    }
                ),
                "",
                "TIMEOUT",
                "print timeout",
            ),
            (
                "generic_error_status",
                1,
                json.dumps(
                    {
                        "status": "ERROR",
                        "error": "upstream model error",
                        "duration_seconds": 2.0,
                        "num_turns": 1,
                        "usage": {"input_tokens": 100, "output_tokens": 0, "total_tokens": 100},
                    }
                ),
                "stderr detail",
                "DRIVER_ERROR",
                "upstream model error",
            ),
        ]

        for label, rc, stdout_json, stderr_txt, expected_status, expected_substr in cases:
            with self.subTest(case=label):
                with patch("rsilab.drivers.subprocess.run") as mock_run:
                    mock_run.return_value = subprocess.CompletedProcess(
                        args=["agy"],
                        returncode=rc,
                        stdout=stdout_json,
                        stderr=stderr_txt,
                    )
                    res = evaluate_task(
                        task=task,
                        harness=h0,
                        driver=driver,
                        exec_model="gemini-4-carbon-low",
                        task_timeout_sec=150,
                        repo_root=repo_root,
                    )
                self.assertFalse(res.passed)
                self.assertEqual(res.status, expected_status)
                self.assertEqual(res.error_cluster, "timeout_or_driver")
                self.assertIn(expected_substr, res.error_excerpt)
                if stderr_txt:
                    self.assertIn(stderr_txt, res.error_excerpt)

    def test_parse_meta_patch_raw_decode_handles_prose_braces_and_backticks(self) -> None:
        payload = {
            "rationale": "Include ```python\nprint('hi')\n``` guidance inside coding_session.md",
            "target_files": ["coding_session.md"],
            "files": {
                "coding_session.md": "Run:\n```sh\npython3 tool_wrapper.py\n```\n",
            },
        }
        noisy_response = (
            "Thinking notes {not: valid json} and summary {\"step\": 1} before patch:\n"
            "```json\n"
            + json.dumps(payload, indent=2)
            + "\n```\n"
            "Closing remark {done}.\n"
        )
        parsed, err = parse_meta_patch(noisy_response)
        self.assertIsNone(err)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["files"]["coding_session.md"], payload["files"]["coding_session.md"])
        self.assertEqual(parsed["rationale"], payload["rationale"])

    def test_cache_read_ratio_bounded_when_input_excludes_cache_read(self) -> None:
        attempt = AttemptResult(
            task_id="t01_semver_sorter",
            split="train",
            family="spec_edge_cases",
            harness_name="h0_minimal",
            repeat_index=0,
            passed=True,
            score=1.0,
            assertions_passed=12,
            assertions_total=12,
            duration_seconds=5.0,
            num_turns=2,
            input_tokens=2897,
            output_tokens=177,
            thinking_tokens=0,
            cache_read_tokens=16840,
            total_tokens=3074,
            final_state_clean=True,
            tool_wrapper_invoked=True,
            error_cluster="",
            error_excerpt="",
            status="SUCCESS",
            exit_code=0,
        )
        summary = compute_experiment_summary(
            exp_id="cache_test",
            created_at="2026-12-29T00:00:00+00:00",
            driver="agy",
            exec_model="gemini-4-carbon-low",
            meta_model="gemini-4-neon-high",
            max_rounds=1,
            repeats=1,
            max_total_tokens=1_500_000,
            stopped_reason="completed_max_rounds",
            h0_name="h0_minimal",
            textbook_name="textbook_baseline",
            hfinal_name="h0_minimal",
            hfinal_reused_h0_heldout=True,
            h0_train=[attempt],
            textbook_train=None,
            hfinal_train=[attempt],
            h0_heldout=[attempt],
            textbook_heldout=[attempt],
            hfinal_heldout=[attempt],
            rounds=[],
            all_exec_results=[attempt],
            meta_tokens_total=0,
            meta_duration_total=0.0,
        )
        self.assertGreaterEqual(summary.cache_read_ratio, 0.0)
        self.assertLessEqual(summary.cache_read_ratio, 1.0)
        self.assertEqual(summary.cache_read_ratio, round(16840 / (2897 + 16840), 4))

    def test_cli_default_task_timeout_is_180_and_meta_timeout_is_240(self) -> None:
        parser = build_parser()
        eval_args = parser.parse_args(["eval", "--harness", "harnesses/h0_minimal"])
        evolve_args = parser.parse_args(["evolve"])
        self.assertEqual(eval_args.task_timeout, 180)
        self.assertEqual(evolve_args.task_timeout, 180)
        self.assertEqual(evolve_args.meta_timeout, 240)

    def test_parse_agy_json_clean_and_with_preamble_noise(self) -> None:
        clean = json.dumps(
            {
                "conversation_id": "abc",
                "status": "SUCCESS",
                "response": "OK\n",
                "duration_seconds": 3.5,
                "num_turns": 1,
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 20,
                    "thinking_tokens": 0,
                    "cache_read_tokens": 200,
                    "total_tokens": 1020,
                },
            }
        )
        parsed = AgyDriver.parse_agy_json(clean)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["status"], "SUCCESS")

        noisy_single = "INFO starting sandbox...\nWARNING cache miss\n" + clean + "\n"
        parsed_noisy = AgyDriver.parse_agy_json(noisy_single)
        self.assertIsNotNone(parsed_noisy)
        assert parsed_noisy is not None
        self.assertEqual(parsed_noisy["usage"]["total_tokens"], 1020)

        noisy_multiline = "boot log\n{\n  \"status\": \"SUCCESS\",\n  \"response\": \"done\"\n}\n"
        parsed_multi = AgyDriver.parse_agy_json(noisy_multiline)
        self.assertIsNotNone(parsed_multi)
        assert parsed_multi is not None
        self.assertEqual(parsed_multi["response"], "done")

        self.assertIsNone(AgyDriver.parse_agy_json("not json at all"))
        self.assertIsNone(AgyDriver.parse_agy_json(""))

    def test_invoke_handles_timeout_and_malformed_stdout_gracefully(self) -> None:
        driver = AgyDriver(agy_bin="agy")
        with tempfile.TemporaryDirectory() as td:
            with patch("rsilab.drivers.subprocess.run") as mock_run:
                mock_run.side_effect = subprocess.TimeoutExpired(cmd=["agy"], timeout=10)
                out = driver._invoke(Path(td), "hi", "gemini-4-carbon-low", 10)
                self.assertEqual(out.status, "TIMEOUT")
                self.assertEqual(out.exit_code, 124)

            with patch("rsilab.drivers.subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=["agy"],
                    returncode=1,
                    stdout="broken output",
                    stderr="boom",
                )
                out2 = driver._invoke(Path(td), "hi", "gemini-4-carbon-low", 10)
                self.assertEqual(out2.status, "DRIVER_ERROR")
                self.assertIn("Malformed agy JSON", out2.error_excerpt)


if __name__ == "__main__":
    unittest.main()
