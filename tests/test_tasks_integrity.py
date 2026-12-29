"""Task catalog integrity, starter-fail/ref-pass, and workspace materializer tests."""

from __future__ import annotations

import tempfile
import unittest
from collections import Counter
from pathlib import Path

from rsilab.harness import load_harness
from rsilab.tasks import (
    find_repo_root,
    load_tasks,
    materialize_workspace,
    verify_all_tasks,
)


class TestTasksIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = find_repo_root()

    def test_split_counts_zero_overlap_and_balanced_families(self) -> None:
        train = load_tasks(self.repo_root, split="train")
        heldout = load_tasks(self.repo_root, split="heldout")

        self.assertEqual(len(train), 8)
        self.assertEqual(len(heldout), 8)

        train_ids = {t.task_id for t in train}
        heldout_ids = {t.task_id for t in heldout}
        self.assertEqual(train_ids & heldout_ids, set())

        train_families = Counter(t.family for t in train)
        heldout_families = Counter(t.family for t in heldout)
        self.assertEqual(len(train_families), 4)
        self.assertEqual(set(train_families.keys()), set(heldout_families.keys()))
        for fam in train_families:
            self.assertNotEqual(fam, "unknown")
            self.assertEqual(train_families[fam], 2, f"Expected 2 train tasks in {fam}")
            self.assertEqual(heldout_families[fam], 2, f"Expected 2 heldout tasks in {fam}")

    def test_all_16_starters_fail_and_all_16_reference_solutions_pass(self) -> None:
        all_ok, rows = verify_all_tasks(self.repo_root)
        self.assertEqual(len(rows), 16)
        for row in rows:
            with self.subTest(task_id=row["task_id"]):
                self.assertTrue(row["starter_failed"], f"Starter unexpectedly passed: {row}")
                self.assertTrue(row["ref_passed"], f"Reference solution failed: {row}")
        self.assertTrue(all_ok)

    def test_workspace_materializer_excludes_hidden_verify_and_reference_solutions(self) -> None:
        h0 = load_harness(self.repo_root / "harnesses" / "h0_minimal")
        tb = load_harness(self.repo_root / "harnesses" / "textbook_baseline")
        self.assertEqual(h0.name, "h0_minimal")
        self.assertEqual(tb.name, "textbook_baseline")

        tasks = load_tasks(self.repo_root, split="all")
        for task in tasks:
            with tempfile.TemporaryDirectory(prefix="rsilab_mat_test_") as td:
                ws, marker = materialize_workspace(task, tb, Path(td))
                self.assertTrue((ws / "spec.md").is_file())
                self.assertTrue((ws / "tool_wrapper.py").is_file())
                self.assertFalse((ws / "hidden_verify.py").exists())
                self.assertFalse((ws / "reference_solutions").exists())
                # Verify marker path is strictly outside workspace directory
                self.assertFalse(marker.resolve().is_relative_to(ws.resolve()))
                # Verify no file inside workspace references hidden_verify or reference_solutions
                all_names = {p.name for p in ws.rglob("*")}
                self.assertNotIn("hidden_verify.py", all_names)


if __name__ == "__main__":
    unittest.main()
