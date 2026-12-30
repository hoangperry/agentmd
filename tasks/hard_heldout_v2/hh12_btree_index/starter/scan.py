"""Range scan helpers for B+Tree index (buggy starter)."""

from __future__ import annotations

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
    # BUG: ignores include_low / include_high flags
    return [
        (k, v)
        for k, v in iter_all(tree)
        if (low is None or k >= low) and (high is None or k <= high)
    ]
