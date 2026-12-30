"""Buggy B+Tree index implementation (starter)."""

from __future__ import annotations

import bisect
from typing import Any

from node import BTreeNode, validate_tree_invariants


class BTreeIndex:
    def __init__(self, order: int = 4) -> None:
        if order < 3:
            raise ValueError("order must be >= 3")
        self.order = order
        self.root = BTreeNode(is_leaf=True)
        self._size = 0

    def __len__(self) -> int:
        return self._size

    def __contains__(self, key: Any) -> bool:
        sentinel = object()
        return self.get(key, sentinel) is not sentinel

    def height(self) -> int:
        h = 1
        node = self.root
        while not node.is_leaf:
            h += 1
            node = node.children[0]
        return h

    def validate_invariants(self) -> list[str]:
        return validate_tree_invariants(self.root, self.order)

    def _find_leaf(self, key: Any) -> BTreeNode:
        node = self.root
        while not node.is_leaf:
            idx = bisect.bisect_right(node.keys, key)
            node = node.children[idx]
        return node

    def get(self, key: Any, default: Any = None) -> Any:
        leaf = self._find_leaf(key)
        idx = bisect.bisect_left(leaf.keys, key)
        if idx < len(leaf.keys) and leaf.keys[idx] == key:
            return leaf.values[idx]
        return default

    def put(self, key: Any, value: Any) -> None:
        res = self._insert(self.root, key, value)
        if res is not None:
            sep_key, right_node = res
            new_root = BTreeNode(is_leaf=False)
            new_root.keys = [sep_key]
            new_root.children = [self.root, right_node]
            self.root = new_root

    def _insert(self, node: BTreeNode, key: Any, value: Any) -> tuple[Any, BTreeNode] | None:
        if node.is_leaf:
            idx = bisect.bisect_left(node.keys, key)
            if idx < len(node.keys) and node.keys[idx] == key:
                node.values[idx] = value
                return None
            node.keys.insert(idx, key)
            node.values.insert(idx, value)
            self._size += 1
            if len(node.keys) > self.order - 1:
                mid = len(node.keys) // 2
                right = BTreeNode(is_leaf=True)
                right.keys = node.keys[mid:]
                right.values = node.values[mid:]
                node.keys = node.keys[:mid]
                node.values = node.values[:mid]
                # BUG: corrupts leaf sibling chain when node already had a next_leaf
                node.next_leaf = right
                return right.keys[0], right
            return None

        idx = bisect.bisect_right(node.keys, key)
        split = self._insert(node.children[idx], key, value)
        if split is None:
            return None
        sep_key, right_child = split
        node.keys.insert(idx, sep_key)
        node.children.insert(idx + 1, right_child)
        if len(node.keys) > self.order - 1:
            mid = len(node.keys) // 2
            promote = node.keys[mid]
            right = BTreeNode(is_leaf=False)
            # BUG: keeps promote key inside right.keys instead of promoting cleanly
            right.keys = node.keys[mid:]
            right.children = node.children[mid + 1 :]
            node.keys = node.keys[:mid]
            node.children = node.children[: mid + 1]
            return promote, right
        return None

    def delete(self, key: Any) -> bool:
        # BUG: naive delete with zero underflow borrow/merge rebalancing or root shrink
        leaf = self._find_leaf(key)
        idx = bisect.bisect_left(leaf.keys, key)
        if idx < len(leaf.keys) and leaf.keys[idx] == key:
            leaf.keys.pop(idx)
            leaf.values.pop(idx)
            self._size -= 1
            return True
        return False
