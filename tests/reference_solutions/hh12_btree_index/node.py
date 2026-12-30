"""B+Tree node representation and strict structural invariant validator."""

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
    """Validate all B+Tree structural, ordering, depth, and leaf-chain invariants."""
    errors: list[str] = []
    max_keys = order - 1
    min_leaf_keys = math.ceil((order - 1) / 2)
    min_internal_children = math.ceil(order / 2)

    dfs_leaves: list[BTreeNode] = []
    leaf_depths: set[int] = set()

    def _walk(
        node: BTreeNode,
        depth: int,
        is_root: bool,
        lower_bound: Any | None,
        upper_bound: Any | None,
    ) -> None:
        for i in range(len(node.keys) - 1):
            if not (node.keys[i] < node.keys[i + 1]):
                errors.append(f"Non-ascending keys at depth {depth}: {node.keys}")
                break

        if len(node.keys) > max_keys:
            errors.append(f"Node key overflow at depth {depth}: {len(node.keys)} > {max_keys}")

        for k in node.keys:
            if lower_bound is not None and k < lower_bound:
                errors.append(f"Key {k!r} violates lower bound {lower_bound!r}")
            if upper_bound is not None and not (k < upper_bound):
                errors.append(f"Key {k!r} violates upper bound {upper_bound!r}")

        if node.is_leaf:
            if len(node.keys) != len(node.values):
                errors.append(f"Leaf keys/values length mismatch at depth {depth}")
            if not is_root and len(node.keys) < min_leaf_keys:
                errors.append(f"Leaf underflow at depth {depth}: {len(node.keys)} < {min_leaf_keys}")
            leaf_depths.add(depth)
            dfs_leaves.append(node)
            return

        if len(node.children) != len(node.keys) + 1:
            errors.append(
                f"Internal node children count mismatch at depth {depth}: "
                f"{len(node.children)} != {len(node.keys) + 1}"
            )
            return

        if is_root:
            if len(node.children) < 2:
                errors.append(f"Internal root has fewer than 2 children: {len(node.children)}")
        else:
            if len(node.children) < min_internal_children:
                errors.append(
                    f"Internal node underflow at depth {depth}: "
                    f"{len(node.children)} < {min_internal_children}"
                )

        for i, child in enumerate(node.children):
            c_low = node.keys[i - 1] if i > 0 else lower_bound
            c_high = node.keys[i] if i < len(node.keys) else upper_bound
            _walk(child, depth + 1, False, c_low, c_high)

    _walk(root, 0, True, None, None)

    if len(leaf_depths) > 1:
        errors.append(f"Non-uniform leaf depths: {sorted(leaf_depths)}")

    # Verify next_leaf chain visits exact DFS leaves in order and terminates cleanly
    if dfs_leaves:
        seen_chain: list[BTreeNode] = []
        seen_ids: set[int] = set()
        cur: BTreeNode | None = dfs_leaves[0]
        while cur is not None:
            if id(cur) in seen_ids:
                errors.append("Cycle detected in next_leaf sibling chain")
                break
            seen_ids.add(id(cur))
            seen_chain.append(cur)
            cur = cur.next_leaf
        if len(seen_chain) != len(dfs_leaves) or any(a is not b for a, b in zip(seen_chain, dfs_leaves)):
            errors.append(
                f"Leaf sibling chain mismatch: chain len={len(seen_chain)} vs dfs len={len(dfs_leaves)}"
            )
        prev_key: Any = None
        has_prev = False
        for leaf in seen_chain:
            for k in leaf.keys:
                if has_prev and not (prev_key < k):
                    errors.append(f"Leaf chain keys not strictly ascending: {prev_key!r} >= {k!r}")
                prev_key = k
                has_prev = True

    return errors
