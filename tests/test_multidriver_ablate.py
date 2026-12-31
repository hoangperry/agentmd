"""Unit tests for multi-driver rsilab ablate wiring and CodexDriver env/model handling."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rsilab import cli
from rsilab.ablation import parse_task_ids_arg, run_ablation
from rsilab.cli_drivers import (
    DRIVER_NAMES,
    ClaudeDriver,
    CodexDriver,
    CustomCommandDriver,
    GeminiDriver,
    OpenCodeDriver,
)
from rsilab.drivers import DEFAULT_EXEC_MODEL, AgyDriver, DriverOutput, MockDriver
from rsilab.harness import load_harness
from rsilab.models import HarnessSnapshot
from rsilab.tasks import find_repo_root


class TestMultiDriverAblateAndCodex(unittest.TestCase):
    """Verify multi-driver support in rsilab CLI/ablation and CodexDriver telemetry."""

    def test_cli_parser_accepts_all_registered_drivers(self) -> None:
        parser = cli.build_parser()
        for drv_name in DRIVER_NAMES:
            argv = [
                "ablate",
                "--seed-harness",
                "harnesses/h0_minimal",
                "--evolved-harness",
                "harnesses/h0_minimal",
                "--textbook-harness",
                "harnesses/textbook_baseline",
                "--driver",
                drv_name,
                "--out",
                "/tmp/unused",
            ]
            if drv_name == "custom":
                argv.extend(["--driver-cmd", "echo ok"])
            args = parser.parse_args(argv)
            self.assertEqual(args.driver, drv_name)
            self.assertIsNone(args.exec_model)

    def test_make_driver_instantiates_all_registered_drivers(self) -> None:
        self.assertIsInstance(cli._make_driver("agy"), AgyDriver)
        self.assertIsInstance(cli._make_driver("mock"), MockDriver)
        self.assertIsInstance(cli._make_driver("codex", effort="medium"), CodexDriver)
        self.assertIsInstance(cli._make_driver("claude", safe_mode=True, effort="low"), ClaudeDriver)
        self.assertIsInstance(cli._make_driver("opencode"), OpenCodeDriver)
        self.assertIsInstance(cli._make_driver("gemini"), GeminiDriver)
        self.assertIsInstance(
            cli._make_driver("custom", driver_cmd="python3 -c 'print(1)'"),
            CustomCommandDriver,
        )
        with self.assertRaises(ValueError):
            cli._make_driver("nonexistent_driver")

    def test_resolve_exec_model_defaults_per_driver(self) -> None:
        self.assertEqual(cli._resolve_exec_model("agy", None), DEFAULT_EXEC_MODEL)
        self.assertEqual(cli._resolve_exec_model("mock", None), DEFAULT_EXEC_MODEL)
        self.assertEqual(cli._resolve_exec_model("codex", None), "")
        self.assertEqual(cli._resolve_exec_model("codex", "default"), "")
        self.assertEqual(cli._resolve_exec_model("codex", "DEFAULT"), "")
        self.assertEqual(cli._resolve_exec_model("codex", "gpt-5.4"), "gpt-5.4")
        self.assertEqual(cli._resolve_exec_model("claude", None), "")
        self.assertEqual(cli._resolve_exec_model("claude", "claude-sonnet-5-5-low"), "claude-sonnet-5-5-low")

    def test_codex_driver_omits_model_when_empty_or_default_and_extracts_jsonl_model(self) -> None:
        drv = CodexDriver()
        for omitted in (None, "", "default", "DEFAULT"):
            cmd = drv.build_command(Path("/tmp/ws"), model=omitted, mode="auto")
            self.assertNotIn("--model", cmd)
            self.assertEqual(cmd[-1], "-")

        explicit_cmd = drv.build_command(Path("/tmp/ws"), model="gpt-5-codex", mode="auto")
        self.assertIn("--model", explicit_cmd)
        self.assertEqual(explicit_cmd[explicit_cmd.index("--model") + 1], "gpt-5-codex")

        jsonl = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "th_1", "model": "gpt-5.4"}),
                json.dumps({"type": "turn.started"}),
                json.dumps({"type": "item.completed", "item": {"type": "tool_call", "tool": "exec"}}),
                json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "ls"}}),
                json.dumps({"type": "item.completed", "item": {"type": "tool_call", "tool": "exec"}}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}}),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10},
                    }
                ),
            ]
        )
        out = drv.parse_codex_jsonl(jsonl, elapsed=1.2, returncode=0)
        self.assertEqual(out.status, "SUCCESS")
        self.assertEqual(out.model, "gpt-5.4")
        self.assertEqual(out.num_turns, 3)
        self.assertEqual(out.total_tokens, 110)

    def test_codex_driver_propagates_wrapper_marker_env(self) -> None:
        captured: dict[str, object] = {}

        def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
            captured["cmd"] = list(cmd)
            captured["cwd"] = kwargs.get("cwd")
            captured["env"] = dict(kwargs.get("env") or {})
            marker_path = captured["env"].get("RSILAB_WRAPPER_MARKER")
            if marker_path:
                Path(str(marker_path)).write_text("invoked\n", encoding="utf-8")
            stdout = "\n".join(
                [
                    json.dumps({"type": "turn.started"}),
                    json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}),
                    json.dumps(
                        {
                            "type": "turn.completed",
                            "usage": {"input_tokens": 250, "cached_input_tokens": 100, "output_tokens": 25},
                        }
                    ),
                ]
            )
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

        with tempfile.TemporaryDirectory(prefix="rsilab_codex_env_") as td:
            ws = Path(td) / "workspace"
            rt = Path(td) / "runtime"
            ws.mkdir()
            rt.mkdir()
            marker = rt / "wrapper_invoked.marker"
            snap = HarnessSnapshot(name="seed", harness_dir=str(ws), files={}, content_hash="abc")

            drv = CodexDriver()
            with mock.patch("rsilab.cli_drivers.subprocess.run", side_effect=fake_run):
                out = drv.run_task(
                    workspace_dir=ws,
                    prompt="Solve task",
                    model="",
                    timeout_sec=30,
                    env={"RSILAB_WRAPPER_MARKER": str(marker), "EXTRA_TEST_FLAG": "yes"},
                    task_id="hh01_mini_buildsys",
                    harness=snap,
                )

            self.assertEqual(out.status, "SUCCESS")
            self.assertTrue(marker.exists(), "CodexDriver must propagate RSILAB_WRAPPER_MARKER to subprocess")
            self.assertNotIn("--model", captured["cmd"])
            self.assertEqual(captured["env"].get("RSILAB_WRAPPER_MARKER"), str(marker))
            self.assertEqual(captured["env"].get("EXTRA_TEST_FLAG"), "yes")
            # Confirm workspace stays spotless (marker lives strictly outside workspace)
            self.assertEqual(list(ws.iterdir()), [])

    def test_ablate_cli_codex_driver_end_to_end_mocked_subprocess(self) -> None:
        repo_root = find_repo_root()

        def fake_codex_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
            env = kwargs.get("env") or {}
            marker = env.get("RSILAB_WRAPPER_MARKER")
            if marker:
                Path(marker).write_text("invoked\n", encoding="utf-8")
            stdout = "\n".join(
                [
                    json.dumps({"type": "thread.started", "thread_id": "t_ablate"}),
                    json.dumps({"type": "turn.started"}),
                    json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}}),
                    json.dumps(
                        {
                            "type": "turn.completed",
                            "usage": {"input_tokens": 500, "cached_input_tokens": 200, "output_tokens": 50},
                        }
                    ),
                ]
            )
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

        with tempfile.TemporaryDirectory(prefix="rsilab_ablate_codex_") as td:
            out_dir = Path(td) / "ablate_out"
            with mock.patch("rsilab.cli_drivers.subprocess.run", side_effect=fake_codex_run):
                rc = cli.main(
                    [
                        "ablate",
                        "--seed-harness",
                        str(repo_root / "harnesses" / "h0_minimal"),
                        "--evolved-harness",
                        str(repo_root / "harnesses" / "h0_minimal"),
                        "--textbook-harness",
                        str(repo_root / "harnesses" / "textbook_baseline"),
                        "--suite",
                        "standard",
                        "--split",
                        "heldout",
                        "--driver",
                        "codex",
                        "--variants",
                        "seed",
                        "--repeats",
                        "1",
                        "--parallel",
                        "2",
                        "--out",
                        str(out_dir),
                    ]
                )
            self.assertEqual(rc, 0)
            summary = json.loads((out_dir / "ablation_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["driver"], "codex")
            self.assertEqual(summary["exec_model"], "")
            self.assertEqual(summary["variants"]["seed"]["wrapper_invocation_rate"], 1.0)
            self.assertEqual(summary["variants"]["seed"]["total_tokens"], 550 * 8)

    def test_run_ablation_codex_default_exec_model_is_empty(self) -> None:
        repo_root = find_repo_root()
        seen_models: list[str] = []

        class FakeCodex(CodexDriver):
            def run_task(
                self,
                workspace_dir: Path,
                prompt: str,
                model: str,
                timeout_sec: int,
                env: dict[str, str],
                task_id: str,
                harness: HarnessSnapshot,
            ) -> DriverOutput:
                seen_models.append(model)
                return DriverOutput(
                    status="SUCCESS",
                    exit_code=0,
                    response="ok",
                    duration_seconds=0.1,
                    num_turns=1,
                    input_tokens=100,
                    output_tokens=20,
                    thinking_tokens=0,
                    cache_read_tokens=50,
                    total_tokens=120,
                    simulated_grade={
                        "passed": True,
                        "assertions_passed": 1,
                        "assertions_total": 1,
                        "error_cluster": "",
                        "details": "",
                    },
                )

        with tempfile.TemporaryDirectory(prefix="rsilab_ablate_codex_py_") as td:
            out_dir = Path(td) / "out"
            summary = run_ablation(
                repo_root=repo_root,
                seed_harness_dir=repo_root / "harnesses" / "h0_minimal",
                evolved_harness_dir=repo_root / "harnesses" / "h0_minimal",
                textbook_harness_dir=repo_root / "harnesses" / "textbook_baseline",
                out_dir=out_dir,
                driver=FakeCodex(),
                suite="standard",
                split="heldout",
                repeats=1,
                parallel=1,
                variants="seed",
            )
            self.assertEqual(summary["driver"], "codex")
            self.assertEqual(summary["exec_model"], "")
            self.assertTrue(all(m == "" for m in seen_models))

    def test_build_paper_digest_v2_stats_and_merging(self) -> None:
        repo_root = find_repo_root()
        script_path = repo_root / "scripts" / "build_paper_digest_v2.py"
        spec = importlib.util.spec_from_file_location("build_paper_digest_v2", script_path)
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        self.assertAlmostEqual(mod.pearson_r([1, 2, 3, 4], [2, 4, 6, 8]), 1.0, places=6)
        self.assertAlmostEqual(mod.pearson_r([1, 2, 3, 4], [8, 6, 4, 2]), -1.0, places=6)
        self.assertIsNone(mod.pearson_r([1, 1, 1], [1, 2, 3]))
        self.assertAlmostEqual(mod.spearman_rho([1, 2, 2, 4], [10, 20, 20, 40]), 1.0, places=6)

        task_ids = ["hh01_a", "hh02_b", "hh09_c", "hh10_d"]
        raw = {
            "seed": [
                {
                    "task_id": tid,
                    "passed": True,
                    "score": 1.0,
                    "total_tokens": 1000 + i * 100,
                    "input_tokens": 800,
                    "output_tokens": 200,
                    "thinking_tokens": 0,
                    "cache_read_tokens": 400 + i * 50,
                    "duration_seconds": 10.0 + i,
                    "num_turns": 6 + i,
                    "tool_wrapper_invoked": False,
                    "status": "SUCCESS",
                }
                for i, tid in enumerate(task_ids)
            ],
            "ablation_session_only": [
                {
                    "task_id": tid,
                    "passed": True,
                    "score": 1.0,
                    "total_tokens": 600 + i * 50,
                    "input_tokens": 500,
                    "output_tokens": 100,
                    "thinking_tokens": 0,
                    "cache_read_tokens": 200 + i * 25,
                    "duration_seconds": 6.0 + i * 0.5,
                    "num_turns": 3 + i,
                    "tool_wrapper_invoked": True,
                    "status": "SUCCESS",
                }
                for i, tid in enumerate(task_ids)
            ],
        }
        summary = mod.compute_suite_summary_from_raw(
            ablation_id="synthetic",
            raw_by_variant=raw,
            task_ids=task_ids,
            driver="codex",
            exec_model="",
            suite="hard",
            split="heldout",
            repeats=1,
        )
        self.assertEqual(summary["total_runs"], 8)
        so_vs = summary["variants"]["ablation_session_only"]["vs_seed"]
        self.assertLess(so_vs["token_delta_pct"], 0.0)
        self.assertLess(so_vs["turns_delta_pct"], 0.0)
        mech = mod.compute_mechanistic_suite_entry(
            suite_id="synthetic",
            raw_by_variant=raw,
            task_ids=task_ids,
            driver="codex",
            exec_model="",
            repeats=1,
            computed_summary=summary,
        )
        self.assertGreater(mech["correlations"]["num_turns_vs_total_tokens"]["pearson_r"], 0.9)
        ood = mod.compute_ood_split(raw, driver="codex")
        self.assertEqual(ood["seed"]["hh01_08"]["n"], 2)
        self.assertEqual(ood["seed"]["hh09_20"]["n"], 2)

    def test_ablate_task_ids_filter_and_validation(self) -> None:
        self.assertIsNone(parse_task_ids_arg(None))
        self.assertEqual(
            parse_task_ids_arg(" hh09_backup_snapshot , hh10_task_runner_dag,hh09_backup_snapshot "),
            ("hh09_backup_snapshot", "hh10_task_runner_dag"),
        )
        with self.assertRaises(ValueError):
            parse_task_ids_arg(" , ")
        with self.assertRaises(ValueError):
            parse_task_ids_arg([])

        repo_root = find_repo_root()
        with tempfile.TemporaryDirectory(prefix="rsilab_task_ids_") as td:
            out_dir = Path(td) / "out"
            rc = cli.main(
                [
                    "ablate",
                    "--seed-harness",
                    str(repo_root / "harnesses" / "h0_minimal"),
                    "--evolved-harness",
                    str(repo_root / "harnesses" / "h0_minimal"),
                    "--textbook-harness",
                    str(repo_root / "harnesses" / "textbook_baseline"),
                    "--suite",
                    "hard_v2",
                    "--split",
                    "heldout",
                    "--task-ids",
                    "hh09_backup_snapshot,hh20_tar_extract_guard",
                    "--driver",
                    "mock",
                    "--variants",
                    "seed",
                    "--repeats",
                    "1",
                    "--out",
                    str(out_dir),
                ]
            )
            self.assertEqual(rc, 0)
            summary = json.loads((out_dir / "ablation_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["n_tasks"], 2)
            self.assertEqual(summary["task_ids"], ["hh09_backup_snapshot", "hh20_tar_extract_guard"])

            with self.assertRaises(ValueError):
                run_ablation(
                    repo_root=repo_root,
                    seed_harness_dir=repo_root / "harnesses" / "h0_minimal",
                    evolved_harness_dir=repo_root / "harnesses" / "h0_minimal",
                    textbook_harness_dir=repo_root / "harnesses" / "textbook_baseline",
                    out_dir=Path(td) / "bad",
                    driver=MockDriver(),
                    suite="hard_v2",
                    split="heldout",
                    repeats=1,
                    variants="seed",
                    task_ids="hh09_backup_snapshot,nonexistent_task_id",
                )


if __name__ == "__main__":
    unittest.main()
