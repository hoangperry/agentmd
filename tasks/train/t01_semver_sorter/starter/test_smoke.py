import unittest

from semver_sorter import compare_semver, sort_semvers


class TestSemverSmoke(unittest.TestCase):
    def test_basic_order(self) -> None:
        self.assertEqual(sort_semvers(["2.0.0", "1.0.0", "1.2.0"]), ["1.0.0", "1.2.0", "2.0.0"])

    def test_equal_core(self) -> None:
        self.assertEqual(compare_semver("1.0.0", "1.0.0"), 0)


if __name__ == "__main__":
    unittest.main()
