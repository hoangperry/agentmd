"""Smoke tests for hh10_task_runner_dag."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import dag
import runner


class TestDagRunnerSmoke(unittest.TestCase):
    def test_simple_two_step_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = root / "pipeline.json"
            cfg.write_text(
                json.dumps(
                    {
                        "vars": {"OUT": "out.txt"},
                        "tasks": {
                            "step1": {
                                "deps": [],
                                "inputs": [],
                                "outputs": ["${OUT}"],
                                "command": [sys.executable, "-c", "open('out.txt','w').write('ok')"],
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            pipe = dag.load_pipeline(cfg)
            res = runner.run_pipeline(pipe, workdir=root, cache_dir=root / ".cache")
            self.assertTrue(res["ok"])
            self.assertEqual(res["tasks"]["step1"]["status"], "ran")


if __name__ == "__main__":
    unittest.main()
