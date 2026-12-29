"""Basic smoke test for hh01_mini_buildsys."""

from __future__ import annotations

import unittest

from graph import BuildGraph, Target


class TestSmoke(unittest.TestCase):
    def test_add_target(self) -> None:
        g = BuildGraph()
        g.add_target(Target("a"))
        self.assertEqual(g.get_target("a").name, "a")


if __name__ == "__main__":
    unittest.main()
