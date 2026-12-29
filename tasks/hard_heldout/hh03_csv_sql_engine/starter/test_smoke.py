"""Basic smoke test for hh03_csv_sql_engine."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from csv_sql import execute_sql


class TestSmoke(unittest.TestCase):
    def test_select_star(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "items.csv"
            p.write_text("id,name\n1,apple\n", encoding="utf-8")
            rows = execute_sql("SELECT * FROM items", {"items": p})
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "apple")


if __name__ == "__main__":
    unittest.main()
