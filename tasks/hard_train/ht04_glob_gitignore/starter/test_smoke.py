"""Basic smoke test for ht04_glob_gitignore."""

from __future__ import annotations

import unittest

from gitignore_matcher import GitignoreMatcher


class TestSmoke(unittest.TestCase):
    def test_simple_extension(self) -> None:
        m = GitignoreMatcher({"": ["*.log"]})
        self.assertTrue(m.is_ignored("app.log"))
        self.assertFalse(m.is_ignored("app.py"))


if __name__ == "__main__":
    unittest.main()
