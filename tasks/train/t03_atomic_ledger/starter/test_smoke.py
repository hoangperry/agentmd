import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestLedgerSmoke(unittest.TestCase):
    def test_append_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "book.jsonl"
            r1 = subprocess.run(
                [sys.executable, "ledger.py", "append", str(ledger), "--row", '{"id":"r1","account":"cash","amount_cents":500}'],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r1.returncode, 0)
            r2 = subprocess.run(
                [sys.executable, "ledger.py", "summary", str(ledger)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r2.returncode, 0)
            data = json.loads(r2.stdout)
            self.assertEqual(data["total_cents"], 500)


if __name__ == "__main__":
    unittest.main()
