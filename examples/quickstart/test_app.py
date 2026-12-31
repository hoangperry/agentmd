"""Unit tests for the self-contained agentmd offline quickstart demo."""

from __future__ import annotations

import unittest

from calc import add, clamp, safe_div, sub
from text_utils import normalize_whitespace, slugify, truncate_ellipsis


class TestQuickstartApp(unittest.TestCase):
    def test_calc_operations_and_bounds(self) -> None:
        self.assertEqual(add(2, 3), 5)
        self.assertEqual(sub(10, 4), 6)
        self.assertAlmostEqual(safe_div(9, 2), 4.5)
        with self.assertRaises(ValueError):
            safe_div(1, 0)
        self.assertEqual(clamp(15, 0, 10), 10)
        self.assertEqual(clamp(-3, 0, 10), 0)
        with self.assertRaises(ValueError):
            clamp(5, 10, 1)

    def test_text_utils_normalization_and_truncation(self) -> None:
        self.assertEqual(normalize_whitespace("  hello\t\nworld  "), "hello world")
        self.assertEqual(slugify("AgentMD: Quickstart Demo!"), "agentmd-quickstart-demo")
        self.assertEqual(truncate_ellipsis("short text", 20), "short text")
        self.assertEqual(truncate_ellipsis("hello world example", 12), "hello world\u2026")
        with self.assertRaises(ValueError):
            truncate_ellipsis("abc", 0)


if __name__ == "__main__":
    unittest.main()
