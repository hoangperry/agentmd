"""Basic smoke test for hh05_patch_3way."""

from __future__ import annotations

import unittest

from merger import merge_texts


class TestSmoke(unittest.TestCase):
    def test_identical_inputs(self) -> None:
        res = merge_texts("a\nb\n", "a\nb\n", "a\nb\n")
        self.assertFalse(res.has_conflicts)
        self.assertEqual(res.merged_text, "a\nb\n")


if __name__ == "__main__":
    unittest.main()
