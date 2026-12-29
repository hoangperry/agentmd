"""Basic smoke test for ht08_semver_resolver."""

from __future__ import annotations

import unittest

from constraints import parse_version


class TestSmoke(unittest.TestCase):
    def test_parse_version(self) -> None:
        v = parse_version("1.2.3")
        self.assertEqual((v.major, v.minor, v.patch), (1, 2, 3))


if __name__ == "__main__":
    unittest.main()
