"""B+Tree node representation and invariant checker (buggy starter)."""

from __future__ import annotations

import math
from typing import Any


class BTreeNode:
    def __init__(self, is_leaf: bool) -> None:
        self.is_leaf = is_leaf
        self.keys: list[Any] = []
        self.values: list[Any] = []
        self.children: list[BTreeNode] = []
        self.next_leaf: BTreeNode | None = None


def validate_tree_invariants(root: BTreeNode, order: int) -> list[str]:
    # BUG: incomplete invariant checker (skips leaf depth, min-keys, and next_leaf link validation)
    errors: list[str] = []
    if len(root.keys) > order - 1:
        errors.append("Root overflow")
    return errors
