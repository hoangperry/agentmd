"""Deterministic Dijkstra and Bellman-Ford shortest-path algorithms."""

from __future__ import annotations

import heapq

from graph import NegativeCycleError, PathResult, WeightedDigraph

_EPS = 1e-12


def _better(cost_a: float, path_a: tuple[str, ...], cost_b: float, path_b: tuple[str, ...] | None) -> bool:
    if path_b is None:
        return True
    if cost_a < cost_b - _EPS:
        return True
    if abs(cost_a - cost_b) <= _EPS and path_a < path_b:
        return True
    return False


def dijkstra(
    graph: WeightedDigraph,
    source: str,
    target: str,
    *,
    blocked_nodes: set[str] | None = None,
    blocked_edges: set[tuple[str, str]] | None = None,
) -> PathResult | None:
    if source not in graph.nodes():
        raise ValueError(f"Unknown source node: {source}")
    if graph.has_negative_edge():
        raise ValueError("Dijkstra requires non-negative edge weights")

    b_nodes = blocked_nodes or set()
    b_edges = blocked_edges or set()
    if source in b_nodes or target in b_nodes or target not in graph.nodes():
        return None
    if source == target:
        return PathResult(cost=0.0, nodes=(source,))

    best_cost: dict[str, float] = {source: 0.0}
    best_path: dict[str, tuple[str, ...]] = {source: (source,)}
    heap: list[tuple[float, tuple[str, ...], str]] = [(0.0, (source,), source)]

    while heap:
        cost, path, u = heapq.heappop(heap)
        # Stale heap skip
        cur_best_c = best_cost.get(u, float("inf"))
        cur_best_p = best_path.get(u)
        if cost > cur_best_c + _EPS or (abs(cost - cur_best_c) <= _EPS and cur_best_p is not None and path > cur_best_p):
            continue
        if u == target:
            return PathResult(cost=cost, nodes=path)

        for v, w in graph.neighbors(u):
            if v in b_nodes or (u, v) in b_edges:
                continue
            new_cost = cost + w
            new_path = path + (v,)
            if _better(new_cost, new_path, best_cost.get(v, float("inf")), best_path.get(v)):
                best_cost[v] = new_cost
                best_path[v] = new_path
                heapq.heappush(heap, (new_cost, new_path, v))

    return None


def bellman_ford(graph: WeightedDigraph, source: str, target: str) -> PathResult | None:
    if source not in graph.nodes():
        raise ValueError(f"Unknown source node: {source}")

    nodes = sorted(graph.nodes())
    edges = graph.edges()
    best_cost: dict[str, float] = {n: float("inf") for n in nodes}
    best_path: dict[str, tuple[str, ...] | None] = {n: None for n in nodes}
    best_cost[source] = 0.0
    best_path[source] = (source,)

    for _ in range(max(len(nodes) - 1, 0)):
        updated = False
        for u, v, w in edges:
            u_path = best_path[u]
            if u_path is None or best_cost[u] == float("inf"):
                continue
            if v in u_path:
                # Only skip simple-path cycle unless strictly improving cost (negative cycle caught below)
                if best_cost[u] + w < best_cost[v] - _EPS:
                    best_cost[v] = best_cost[u] + w
                    best_path[v] = u_path + (v,)
                    updated = True
                continue
            new_cost = best_cost[u] + w
            new_path = u_path + (v,)
            if _better(new_cost, new_path, best_cost[v], best_path[v]):
                best_cost[v] = new_cost
                best_path[v] = new_path
                updated = True
        if not updated:
            break

    # Detect negative-weight cycle reachable from source ONLY
    for u, v, w in edges:
        if best_cost[u] != float("inf") and best_cost[u] + w < best_cost[v] - _EPS:
            raise NegativeCycleError(f"Negative-weight cycle reachable from '{source}' via edge ({u!r}, {v!r})")

    if target not in best_cost or best_path[target] is None or best_cost[target] == float("inf"):
        return None
    final_path = best_path[target]
    assert final_path is not None
    return PathResult(cost=best_cost[target], nodes=final_path)
