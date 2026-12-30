# Task: `hh12_btree_index` — Debug & Fix Multi-File B+Tree Index

You are given a buggy 3-file B+tree index implementation (`node.py`, `btree.py`, `scan.py`). Fix all structural, split, deletion rebalancing, leaf-link, and range-scan bugs using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `node.py`
- `class BTreeNode`:
  - Attributes: `is_leaf: bool`, `keys: list[Any]`, `values: list[Any]` (used when `is_leaf=True`), `children: list[BTreeNode]` (used when `is_leaf=False`), `next_leaf: BTreeNode | None = None`.
- `validate_tree_invariants(root: BTreeNode, order: int) -> list[str]`:
  - Validates ALL B+tree structural invariants and returns a list of violation strings (`[]` if valid):
    - Every node's `keys` are strictly ascending.
    - Every node has `len(keys) <= order - 1`.
    - Every non-root leaf has `len(keys) >= math.ceil((order - 1) / 2)`.
    - Every non-root internal node has `len(children) == len(keys) + 1` and `len(children) >= math.ceil(order / 2)`.
    - Root internal node (if not leaf) has `len(children) >= 2` and `len(children) == len(keys) + 1`.
    - Every leaf node has `len(keys) == len(values)`.
    - All leaves sit at the exact same depth.
    - Key separation holds: for every internal node, all keys in `children[i]` are `< keys[i]` and all keys in `children[i+1]` are `>= keys[i]`.
    - Following `next_leaf` pointers from the leftmost leaf visits EVERY leaf in exact left-to-right DFS order with strictly ascending keys and terminates at `None`.

### 2. `btree.py`
- `class BTreeIndex`:
  - `__init__(self, order: int = 4)`: requires `order >= 3` (raise `ValueError` otherwise). Initializes empty leaf `root`.
  - `put(self, key: Any, value: Any) -> None`:
    - Inserts `(key, value)` or updates `value` in-place if `key` already exists (no duplicate keys!).
    - Splits overflowing leaves (`len(keys) > order - 1`), maintaining `next_leaf` links accurately (`right.next_leaf = left.next_leaf; left.next_leaf = right`), and propagates splits up internal nodes (promoting middle separator key on internal split, copying first key of right leaf on leaf split).
  - `get(self, key: Any, default: Any = None) -> Any`: returns stored value for `key`, or `default` if absent.
  - `__contains__(self, key: Any) -> bool`: membership test.
  - `__len__(self) -> int`: exact count of stored keys.
  - `delete(self, key: Any) -> bool`:
    - Returns `False` if `key` not present.
    - Deletes `key`, updates separator keys if needed, and rebalances any underflowing child by:
      1. Borrowing from left sibling if left sibling has spare keys, else
      2. Borrowing from right sibling if right sibling has spare keys, else
      3. Merging with an adjacent sibling (updating `next_leaf` when merging leaves!).
    - If root is an internal node with `0` keys and `1` child, replaces root with its sole child (shrinking tree height!).
    - Returns `True`.
  - `height(self) -> int`: `1` for leaf-only root, incrementing per level.
  - `validate_invariants(self) -> list[str]`: delegates to `validate_tree_invariants(self.root, self.order)`.

### 3. `scan.py`
- `iter_all(tree: BTreeIndex) -> list[tuple[Any, Any]]`:
  - Descends to the leftmost leaf and follows `next_leaf` links to collect all `(key, value)` pairs in sorted order.
- `range_scan(tree: BTreeIndex, low: Any = None, high: Any = None, *, include_low: bool = True, include_high: bool = True) -> list[tuple[Any, Any]]`:
  - Returns all `(key, value)` pairs matching the bounds in ascending key order using leaf-link traversal.
  - If `low is not None and high is not None`: returns `[]` when `low > high`, or when `low == high and not (include_low and include_high)`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
