"""Smoke tests for hh09_backup_snapshot."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import snapshot


class TestBackupSmoke(unittest.TestCase):
    def test_basic_backup_and_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "src"
            repo = root / "repo"
            out = root / "out"
            src.mkdir()
            (src / "hello.txt").write_text("hello world\n", encoding="utf-8")

            res = snapshot.create_snapshot(repo, src, "s1", chunk_size=8)
            self.assertEqual(res["file_count"], 1)
            ver = snapshot.verify_snapshot(repo, "s1")
            self.assertTrue(ver["ok"])
            snapshot.restore_snapshot(repo, "s1", out)
            self.assertEqual((out / "hello.txt").read_text(encoding="utf-8"), "hello world\n")


if __name__ == "__main__":
    unittest.main()
