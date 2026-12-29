"""End-to-end 3-round mock evolution tests and AgyDriver CLI/JSON parser unit tests."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from rsilab.drivers import AgyDriver, MockDriver
from rsilab.evolver import run_evolution
from rsilab.report import format_comparison_table
from rsilab.tasks import find_repo_root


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

            # Fast deterministic execution (< 3s; typically < 0.5s)
            self.assertLess(elapsed, 5.0, f"Mock E2E took too long: {elapsed:.2f}s")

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
        cmd = driver.build_command(
            model="gemini-4-carbon-low",
            timeout_sec=90,
            prompt=prompt,
        )
        self.assertEqual(cmd[0], "agy")
        self.assertIn("--sandbox", cmd)
        self.assertIn("--disable-slash-commands", cmd)
        self.assertEqual(cmd[cmd.index("--mode") + 1], "accept-edits")
        self.assertEqual(cmd[cmd.index("--output-format") + 1], "json")
        self.assertEqual(cmd[cmd.index("--model") + 1], "gemini-4-carbon-low")
        self.assertEqual(cmd[cmd.index("--print-timeout") + 1], "90s")
        # CRITICAL: -p <prompt> MUST be the final two tokens and NEVER followed by --sandbox
        self.assertEqual(cmd[-2:], ["-p", prompt])
        self.assertNotEqual(cmd[cmd.index("-p") + 1], "--sandbox")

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
