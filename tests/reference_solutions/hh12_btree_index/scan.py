"""Leaf-linked full scan and bounded range scan for B+Tree index."""

from __future__ import annotations

import bisect
from typing import Any

from btree import BTreeIndex


def iter_all(tree: BTreeIndex) -> list[tuple[Any, Any]]:
    node = tree.root
    while not node.is_leaf:
        node = node.children[0]
    out: list[tuple[Any, Any]] = []
    while node is not None:
        for k, v in zip(node.keys, node.values):
            out.append((k, v))
        node = node.next_leaf
    return out


def range_scan(
    tree: BTreeIndex,
    low: Any = None,
    high: Any = None,
    *,
    include_low: bool = True,
    include_high: bool = True,
) -> list[tuple[Any, Any]]:
    if low is not None and high is not None:
        if low > high:
            return []
        if low == high and not (include_low and include_high):
            return []

    if low is None:
        leaf = tree.root
        while not leaf.is_leaf:
            leaf = leaf.children[0]
        start_idx = 0
    else:
        leaf = tree._find_leaf(low)
        start_idx = (
            bisect.bisect_left(leaf.keys, low)
            if include_low
            else bisect.bisect_right(leaf.keys, low)
        )

    out: list[tuple[Any, Any]] = []
    cur = leaf
    idx = start_idx
    while cur is not None:
        for i in range(idx, len(cur.keys)):
            k = cur.keys[i]
            if high is not None:
                if (include_high and k > high) or (not include_high and k >= high):
                    return out
            out.append((k, cur.values[i]))
        cur = cur.next_leaf
        idx = 0
    return out
