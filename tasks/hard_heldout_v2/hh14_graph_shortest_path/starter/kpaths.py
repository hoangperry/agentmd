"""Buggy Yen k-shortest simple paths implementation (starter)."""

from __future__ import annotations

from graph import PathResult, WeightedDigraph
from shortest import dijkstra


def yen_k_shortest_paths(
    graph: WeightedDigraph,
    source: str,
    target: str,
    k: int,
) -> list[PathResult]:
    # BUG: only returns single shortest path instead of k shortest simple paths
    first = dijkstra(graph, source, target)
    return [first] if first is not None else []
