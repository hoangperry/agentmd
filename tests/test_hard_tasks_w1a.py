"""Integrity, starter-fail, reference-pass, smoke-test, and latency tests for Wave 1A hard tasks."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from rsilab.harness import load_harness
from rsilab.tasks import (
    find_repo_root,
    load_tasks,
    materialize_workspace,
    run_hidden_verify,
    verify_all_tasks,
)

EXPECTED_HARD_TRAIN = {
    "ht01_mini_vcs",
    "ht02_mini_orm",
    "ht03_toml_subset",
    "ht04_glob_gitignore",
}
EXPECTED_HARD_HELDOUT = {
    "hh01_mini_buildsys",
    "hh02_mini_http_router",
    "hh03_csv_sql_engine",
    "hh04_markdown_ast",
}


class TestHardTasksW1A(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = find_repo_root()

    def test_hard_suite_catalog_counts_and_zero_overlap(self) -> None:
        hard_train = load_tasks(self.repo_root, split="train", suite="hard")
        hard_heldout = load_tasks(self.repo_root, split="heldout", suite="hard")

        train_ids = {t.task_id for t in hard_train}
        heldout_ids = {t.task_id for t in hard_heldout}
        self.assertTrue(EXPECTED_HARD_TRAIN.issubset(train_ids))
        self.assertTrue(EXPECTED_HARD_HELDOUT.issubset(heldout_ids))
        self.assertEqual(train_ids & heldout_ids, set())

        for t in hard_train:
            self.assertEqual(t.split, "train")
            self.assertEqual(t.suite, "hard")
            self.assertNotEqual(t.family, "unknown")
        for t in hard_heldout:
            self.assertEqual(t.split, "heldout")
            self.assertEqual(t.suite, "hard")
            self.assertNotEqual(t.family, "unknown")

        all_tasks = load_tasks(self.repo_root, split="all", suite="all")
        self.assertGreaterEqual(len(all_tasks), 24)

    def test_verify_all_tasks_suite_all_passes_24_of_24(self) -> None:
        all_ok, rows = verify_all_tasks(self.repo_root, suite="all")
        self.assertGreaterEqual(len(rows), 24)
        for row in rows:
            with self.subTest(task_id=row["task_id"]):
                self.assertTrue(row["starter_failed"], f"Starter unexpectedly passed: {row}")
                self.assertTrue(row["ref_passed"], f"Reference failed: {row}")
                if row["suite"] == "hard":
                    passed_n, total_n = (int(x) for x in row["ref_assertions"].split("/"))
                    self.assertGreaterEqual(total_n, 10, f"Hard task {row['task_id']} needs >= 10 assertions")
                    self.assertEqual(passed_n, total_n)
        self.assertTrue(all_ok)

    def test_hard_tasks_smoke_tests_pass_on_reference_and_verifier_is_fast(self) -> None:
        hard_tasks = load_tasks(self.repo_root, split="all", suite="hard")
        ref_root = self.repo_root / "tests" / "reference_solutions"
        tb = load_harness(self.repo_root / "harnesses" / "textbook_baseline")

        for task in hard_tasks:
            with self.subTest(task_id=task.task_id):
                with tempfile.TemporaryDirectory(prefix=f"w1a_smoke_{task.task_id}_") as td:
                    ws, marker = materialize_workspace(task, tb, Path(td))
                    self.assertFalse((ws / "hidden_verify.py").exists())
                    self.assertFalse(marker.resolve().is_relative_to(ws.resolve()))

                    # Overlay reference solution and run starter smoke tests + timed hidden_verify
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
                    grade = run_hidden_verify(task, ws, repo_root=self.repo_root)
                    elapsed = time.monotonic() - t0
                    self.assertTrue(grade["passed"], f"Verifier failed on ref for {task.task_id}: {grade}")
                    self.assertLess(elapsed, 2.0, f"Verifier too slow for {task.task_id}: {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
