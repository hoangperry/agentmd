import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestCsvPipelineSmoke(unittest.TestCase):
    def test_basic_filter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "in.csv"
            out = Path(td) / "out.csv"
            inp.write_text("id,status,amt\n1,ok,10\n2,bad,20\n", encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "csv_pipeline.py", str(inp), str(out), "--filter", "status=ok"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 0)
            self.assertIn("1,ok,10", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
