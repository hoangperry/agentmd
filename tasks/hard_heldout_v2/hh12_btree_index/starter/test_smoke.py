"""Smoke tests for hh12_btree_index."""

from __future__ import annotations

import unittest

from btree import BTreeIndex
from scan import iter_all, range_scan


class TestBTreeSmoke(unittest.TestCase):
    def test_basic_put_get_scan(self) -> None:
        tree = BTreeIndex(order=4)
        for i in [5, 2, 8, 1]:
            tree.put(i, f"v{i}")
        self.assertEqual(tree.get(2), "v2")
        self.assertEqual(len(tree), 4)
        self.assertEqual(iter_all(tree), [(1, "v1"), (2, "v2"), (5, "v5"), (8, "v8")])
        self.assertEqual(range_scan(tree, 2, 5), [(2, "v2"), (5, "v5")])


if __name__ == "__main__":
    unittest.main()
