"""Basic smoke test for ht05_wal_kvstore."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from store import KVStore


class TestSmoke(unittest.TestCase):
    def test_put_get_delete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kv = KVStore(Path(td))
            kv.put("a", "1")
            self.assertEqual(kv.get("a"), "1")
            self.assertTrue(kv.delete("a"))
            self.assertIsNone(kv.get("a"))


if __name__ == "__main__":
    unittest.main()
