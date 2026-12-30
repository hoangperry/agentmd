"""Full 32-task catalog integrity tests (16 standard + 16 hard: 8 hard_train + 8 hard_heldout)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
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
    "ht05_wal_kvstore",
    "ht06_job_queue",
    "ht07_accounting_ledger",
    "ht08_semver_resolver",
}

EXPECTED_HARD_HELDOUT = {
    "hh01_mini_buildsys",
    "hh02_mini_http_router",
    "hh03_csv_sql_engine",
    "hh04_markdown_ast",
    "hh05_patch_3way",
    "hh06_template_sandbox",
    "hh07_calendar_tz",
    "hh08_event_sourcing",
}

WAVE1B_IDS = {
    "ht05_wal_kvstore",
    "ht06_job_queue",
    "ht07_accounting_ledger",
    "ht08_semver_resolver",
    "hh05_patch_3way",
    "hh06_template_sandbox",
    "hh07_calendar_tz",
    "hh08_event_sourcing",
}


class TestFullHardCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = find_repo_root()

    def test_exact_8_hard_train_8_hard_heldout_balanced_families_and_zero_overlap_across_32(self) -> None:
        std_train = load_tasks(self.repo_root, split="train", suite="standard")
        std_heldout = load_tasks(self.repo_root, split="heldout", suite="standard")
        hard_train = load_tasks(self.repo_root, split="train", suite="hard")
        hard_heldout = load_tasks(self.repo_root, split="heldout", suite="hard")
        all_tasks = load_tasks(self.repo_root, split="all", suite="all")

        self.assertEqual(len(std_train), 8)
        self.assertEqual(len(std_heldout), 8)
        self.assertEqual(len(hard_train), 8)
        self.assertEqual(len(hard_heldout), 8)
        self.assertGreaterEqual(len(all_tasks), 32)

        ht_ids = {t.task_id for t in hard_train}
        hh_ids = {t.task_id for t in hard_heldout}
        self.assertEqual(ht_ids, EXPECTED_HARD_TRAIN)
        self.assertEqual(hh_ids, EXPECTED_HARD_HELDOUT)

        # Zero ID overlap across all 4 buckets (32 unique task IDs)
        all_ids = [t.task_id for t in all_tasks]
        self.assertEqual(len(all_ids), len(set(all_ids)), "Duplicate task IDs across 32-task catalog")

        # Balanced families in hard suite: 4 families, 2 hard_train + 2 hard_heldout each
        ht_fams = Counter(t.family for t in hard_train)
        hh_fams = Counter(t.family for t in hard_heldout)
        self.assertEqual(len(ht_fams), 4)
        self.assertEqual(set(ht_fams.keys()), set(hh_fams.keys()))
        for fam in ht_fams:
            self.assertNotEqual(fam, "unknown")
            self.assertEqual(ht_fams[fam], 2, f"Expected 2 hard_train tasks in {fam}, got {ht_fams[fam]}")
            self.assertEqual(hh_fams[fam], 2, f"Expected 2 hard_heldout tasks in {fam}, got {hh_fams[fam]}")

    def test_verify_all_32_tasks_starter_fail_and_ref_pass(self) -> None:
        all_ok, rows = verify_all_tasks(self.repo_root, suite="all")
        self.assertGreaterEqual(len(rows), 32)
        for row in rows:
            with self.subTest(task_id=row["task_id"]):
                self.assertTrue(row["starter_failed"], f"Starter unexpectedly passed: {row}")
                self.assertTrue(row["ref_passed"], f"Reference failed: {row}")
                passed_n, total_n = (int(x) for x in row["ref_assertions"].split("/"))
                self.assertEqual(passed_n, total_n)
                if row["task_id"] in WAVE1B_IDS:
                    self.assertGreaterEqual(total_n, 12, f"Wave 1B task {row['task_id']} needs >= 12 assertions")
        self.assertTrue(all_ok)

    def test_wave1b_smoke_tests_and_verifier_latency(self) -> None:
        hard_tasks = [
            t for t in load_tasks(self.repo_root, split="all", suite="hard")
            if t.task_id in WAVE1B_IDS
        ]
        self.assertEqual(len(hard_tasks), 8)
        ref_root = self.repo_root / "tests" / "reference_solutions"
        tb = load_harness(self.repo_root / "harnesses" / "textbook_baseline")

        for task in hard_tasks:
            with self.subTest(task_id=task.task_id):
                with tempfile.TemporaryDirectory(prefix=f"w1b_smoke_{task.task_id}_") as td:
                    ws, marker = materialize_workspace(task, tb, Path(td))
                    self.assertFalse((ws / "hidden_verify.py").exists())
                    self.assertFalse(marker.resolve().is_relative_to(ws.resolve()))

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
                    self.assertTrue(grade["passed"], f"Verifier failed for {task.task_id}: {grade}")
                    self.assertGreaterEqual(grade["assertions_total"], 12)
                    self.assertLess(elapsed, 2.0, f"Verifier too slow for {task.task_id}: {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
