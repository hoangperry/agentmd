import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlite_migrator import apply_migrations


class TestMigratorSmoke(unittest.TestCase):
    def test_single_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mdir = Path(td) / "migrations"
            mdir.mkdir()
            (mdir / "001_init.sql").write_text("CREATE TABLE items (id INTEGER PRIMARY KEY);\n", encoding="utf-8")
            db = Path(td) / "app.db"
            applied = apply_migrations(db, mdir)
            self.assertEqual(applied, ["001"])
            conn = sqlite3.connect(str(db))
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            conn.close()
            self.assertIn("items", tables)


if __name__ == "__main__":
    unittest.main()
