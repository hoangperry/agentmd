import unittest

from diff_applier import apply_unified_diff


class TestDiffApplierSmoke(unittest.TestCase):
    def test_single_hunk_replace(self) -> None:
        orig = "a\nb\nc\n"
        patch = "--- a/f.txt\n+++ b/f.txt\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n"
        self.assertEqual(apply_unified_diff(orig, patch), "a\nB\nc\n")


if __name__ == "__main__":
    unittest.main()
