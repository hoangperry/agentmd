"""Buggy Dijkstra and Bellman-Ford implementations (starter)."""

from __future__ import annotations

import heapq

from graph import NegativeCycleError, PathResult, WeightedDigraph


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
    # BUG: forgets negative edge check, ignores blocked_nodes/blocked_edges, no lexicographic tie-breaking
    dist: dict[str, float] = {source: 0.0}
    prev: dict[str, str] = {}
    heap: list[tuple[float, str]] = [(0.0, source)]
    while heap:
        d, u = heapq.heappop(heap)
        if u == target:
            break
        for v, w in graph.neighbors(u):
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))
    if target not in dist:
        return None
    path = [target]
    cur = target
    while cur != source:
        cur = prev[cur]
        path.append(cur)
    path.reverse()
    return PathResult(cost=dist[target], nodes=tuple(path))


def bellman_ford(graph: WeightedDigraph, source: str, target: str) -> PathResult | None:
    if source not in graph.nodes():
        raise ValueError(f"Unknown source node: {source}")
    # BUG: never detects negative cycles and does not tie-break paths lexicographically
    nodes = sorted(graph.nodes())
    edges = graph.edges()
    dist: dict[str, float] = {n: float("inf") for n in nodes}
    prev: dict[str, str] = {}
    dist[source] = 0.0
    for _ in range(len(nodes) - 1):
        for u, v, w in edges:
            if dist[u] != float("inf") and dist[u] + w < dist[v]:
                dist[v] = dist[u] + w
                prev[v] = u
    if target not in dist or dist[target] == float("inf"):
        return None
    path = [target]
    cur = target
    while cur != source:
        cur = prev[cur]
        path.append(cur)
    path.reverse()
    return PathResult(cost=dist[target], nodes=tuple(path))
