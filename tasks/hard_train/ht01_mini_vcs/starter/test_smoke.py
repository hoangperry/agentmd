"""Basic smoke test for ht01_mini_vcs."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from index import commit_staged, log_history, stage_file
from store import init_repo


class TestSmoke(unittest.TestCase):
    def test_init_stage_commit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            init_repo(repo)
            (repo / "hello.txt").write_text("hello\n", encoding="utf-8")
            stage_file(repo, "hello.txt")
            cid = commit_staged(repo, "init")
            self.assertEqual(len(cid), 64)
            self.assertEqual(len(log_history(repo)), 1)


if __name__ == "__main__":
    unittest.main()
