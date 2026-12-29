"""Basic smoke test for hh06_template_sandbox."""

from __future__ import annotations

import unittest

from evaluator import render


class TestSmoke(unittest.TestCase):
    def test_basic_var(self) -> None:
        self.assertEqual(render("Hello {{ name }}!", {"name": "World"}), "Hello World!")


if __name__ == "__main__":
    unittest.main()
