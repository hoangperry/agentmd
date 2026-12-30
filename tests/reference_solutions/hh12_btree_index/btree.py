"""B+Tree index with full split, borrow/merge deletion rebalancing, and leaf links."""

from __future__ import annotations

import bisect
import math
from typing import Any

from node import BTreeNode, validate_tree_invariants


class BTreeIndex:
    def __init__(self, order: int = 4) -> None:
        if order < 3:
            raise ValueError("order must be >= 3")
        self.order = order
        self._max_keys = order - 1
        self._min_leaf_keys = math.ceil((order - 1) / 2)
        self._min_internal_keys = math.ceil(order / 2) - 1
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
        split = self._insert(self.root, key, value)
        if split is not None:
            sep_key, right_node = split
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
            if len(node.keys) > self._max_keys:
                mid = len(node.keys) // 2
                right = BTreeNode(is_leaf=True)
                right.keys = node.keys[mid:]
                right.values = node.values[mid:]
                node.keys = node.keys[:mid]
                node.values = node.values[:mid]
                right.next_leaf = node.next_leaf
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
        if len(node.keys) > self._max_keys:
            mid = len(node.keys) // 2
            promote = node.keys[mid]
            right = BTreeNode(is_leaf=False)
            right.keys = node.keys[mid + 1 :]
            right.children = node.children[mid + 1 :]
            node.keys = node.keys[:mid]
            node.children = node.children[: mid + 1]
            return promote, right
        return None

    def _min_key(self, node: BTreeNode) -> Any:
        cur = node
        while not cur.is_leaf:
            cur = cur.children[0]
        return cur.keys[0]

    def delete(self, key: Any) -> bool:
        deleted = self._delete(self.root, key)
        if not deleted:
            return False
        self._size -= 1
        if not self.root.is_leaf and len(self.root.keys) == 0:
            self.root = self.root.children[0]
        return True

    def _delete(self, node: BTreeNode, key: Any) -> bool:
        if node.is_leaf:
            idx = bisect.bisect_left(node.keys, key)
            if idx < len(node.keys) and node.keys[idx] == key:
                node.keys.pop(idx)
                node.values.pop(idx)
                return True
            return False

        idx = bisect.bisect_right(node.keys, key)
        child = node.children[idx]
        if not self._delete(child, key):
            return False

        # Keep separator key synced with minimum key of right subtree when child still non-empty
        if idx > 0 and child.keys:
            node.keys[idx - 1] = self._min_key(child)

        min_req = self._min_leaf_keys if child.is_leaf else self._min_internal_keys
        if len(child.keys) < min_req:
            self._rebalance_child(node, idx)
        return True

    def _rebalance_child(self, parent: BTreeNode, idx: int) -> None:
        child = parent.children[idx]
        min_req = self._min_leaf_keys if child.is_leaf else self._min_internal_keys

        # 1. Try borrowing from left sibling
        if idx > 0:
            left = parent.children[idx - 1]
            if len(left.keys) > min_req:
                if child.is_leaf:
                    child.keys.insert(0, left.keys.pop())
                    child.values.insert(0, left.values.pop())
                    parent.keys[idx - 1] = child.keys[0]
                else:
                    child.keys.insert(0, parent.keys[idx - 1])
                    parent.keys[idx - 1] = left.keys.pop()
                    child.children.insert(0, left.children.pop())
                return

        # 2. Try borrowing from right sibling
        if idx + 1 < len(parent.children):
            right = parent.children[idx + 1]
            if len(right.keys) > min_req:
                if child.is_leaf:
                    child.keys.append(right.keys.pop(0))
                    child.values.append(right.values.pop(0))
                    parent.keys[idx] = right.keys[0]
                    if idx > 0:
                        parent.keys[idx - 1] = child.keys[0]
                else:
                    child.keys.append(parent.keys[idx])
                    parent.keys[idx] = right.keys.pop(0)
                    child.children.append(right.children.pop(0))
                return

        # 3. Merge with left sibling if present, else right sibling
        if idx > 0:
            left = parent.children[idx - 1]
            sep = parent.keys.pop(idx - 1)
            parent.children.pop(idx)
            if child.is_leaf:
                left.keys.extend(child.keys)
                left.values.extend(child.values)
                left.next_leaf = child.next_leaf
            else:
                left.keys.append(sep)
                left.keys.extend(child.keys)
                left.children.extend(child.children)
        else:
            right = parent.children[idx + 1]
            sep = parent.keys.pop(idx)
            parent.children.pop(idx + 1)
            if child.is_leaf:
                child.keys.extend(right.keys)
                child.values.extend(right.values)
                child.next_leaf = right.next_leaf
            else:
                child.keys.append(sep)
                child.keys.extend(right.keys)
                child.children.extend(right.children)
