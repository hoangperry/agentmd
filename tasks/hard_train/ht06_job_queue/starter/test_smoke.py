"""Basic smoke test for ht06_job_queue."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from queue import JobQueue


class TestSmoke(unittest.TestCase):
    def test_enqueue_returns_id(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            q = JobQueue(Path(td) / "q.sqlite")
            jid = q.enqueue({"task": "send"})
            self.assertGreater(jid, 0)


if __name__ == "__main__":
    unittest.main()
