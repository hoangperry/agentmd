# Task: `hh14_graph_shortest_path` — Debug & Fix Weighted Digraph Router

You are given a buggy 3-file weighted directed graph routing library (`graph.py`, `shortest.py`, `kpaths.py`). Fix all shortest-path, stale-heap, negative-cycle, tie-breaking, and Yen k-shortest simple-path bugs using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `graph.py`
- `class NegativeCycleError(ValueError): pass`
- `@dataclass(frozen=True) class PathResult`:
  - `cost: float`
  - `nodes: tuple[str, ...]`
- `class WeightedDigraph`:
  - `add_node(self, node: str) -> None`
  - `add_edge(self, u: str, v: str, weight: float) -> None`: adds nodes `u` and `v` and sets directed edge `(u, v)` weight to `float(weight)` (replaces existing `(u, v)` weight if already present).
  - `neighbors(self, u: str) -> list[tuple[str, float]]`: returns sorted `(v, weight)` list by neighbor name `v`.
  - `nodes(self) -> set[str]`
  - `edges(self) -> list[tuple[str, str, float]]`: sorted by `(u, v)`.
  - `has_negative_edge(self) -> bool`

### 2. `shortest.py`
- `dijkstra(graph: WeightedDigraph, source: str, target: str, *, blocked_nodes: set[str] | None = None, blocked_edges: set[tuple[str, str]] | None = None) -> PathResult | None`:
  - Raises `ValueError` if `source` is not in `graph`, or if ANY edge in `graph` has `weight < 0`.
  - Respects optional `blocked_nodes` and `blocked_edges` without mutating `graph`.
  - If `source` or `target` is in `blocked_nodes`, returns `None`.
  - If `source == target`, returns `PathResult(0.0, (source,))`.
  - Skips stale heap entries cleanly (`(cost, path)` priority queue) and guarantees **deterministic lexicographic tie-breaking** on `nodes: tuple[str, ...]` whenever two paths have equal cost (within `1e-12`).
  - Returns `None` if `target` is unreachable.
- `bellman_ford(graph: WeightedDigraph, source: str, target: str) -> PathResult | None`:
  - Raises `ValueError` if `source` is not in `graph`.
  - Handles negative edge weights accurately!
  - Raises `NegativeCycleError` if and ONLY if a negative-weight cycle is **reachable from `source`** (MUST NOT raise when a negative cycle exists ONLY in a disconnected component unreachable from `source`!).
  - Guarantees **deterministic lexicographic tie-breaking** on equal-cost shortest paths (within `1e-12`).
  - Returns `PathResult(0.0, (source,))` if `source == target` (unless a negative cycle is reachable from `source`!), or `None` if `target` is unreachable.

### 3. `kpaths.py`
- `yen_k_shortest_paths(graph: WeightedDigraph, source: str, target: str, k: int) -> list[PathResult]`:
  - Raises `ValueError` if `k < 1`, `source not in graph`, or `graph.has_negative_edge()`.
  - Implements Yen's algorithm to find up to `k` shortest **loopless (simple)** paths from `source` to `target`:
    - Every returned path MUST be simple (no repeated nodes).
    - Zero duplicate paths in the output list.
    - Strictly ordered by `(cost, nodes)` (within `1e-12` cost equality broken lexicographically by `nodes`).
    - If fewer than `k` simple paths exist, returns all available simple paths.
    - MUST NOT mutate the caller's `graph`!

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
