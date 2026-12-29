"""Basic smoke test for ht03_toml_subset."""

from __future__ import annotations

import unittest

from toml_subset import loads


class TestSmoke(unittest.TestCase):
    def test_basic_scalars(self) -> None:
        doc = 'title = "demo"\ncount = 42\nenabled = true\n'
        data = loads(doc)
        self.assertEqual(data["title"], "demo")
        self.assertEqual(data["count"], 42)
        self.assertTrue(data["enabled"])


if __name__ == "__main__":
    unittest.main()
