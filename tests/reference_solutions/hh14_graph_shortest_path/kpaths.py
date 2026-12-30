"""Yen's algorithm for k-shortest loopless (simple) paths with deterministic tie-breaking."""

from __future__ import annotations

import heapq

from graph import PathResult, WeightedDigraph
from shortest import dijkstra


def _edge_weight_map(graph: WeightedDigraph) -> dict[tuple[str, str], float]:
    return {(u, v): w for u, v, w in graph.edges()}


def _path_cost(nodes: tuple[str, ...], weights: dict[tuple[str, str], float]) -> float:
    total = 0.0
    for u, v in zip(nodes, nodes[1:]):
        total += weights[(u, v)]
    return total


def yen_k_shortest_paths(
    graph: WeightedDigraph,
    source: str,
    target: str,
    k: int,
) -> list[PathResult]:
    if k < 1:
        raise ValueError("k must be >= 1")
    if source not in graph.nodes():
        raise ValueError(f"Unknown source node: {source}")
    if graph.has_negative_edge():
        raise ValueError("yen_k_shortest_paths requires non-negative edge weights")

    first = dijkstra(graph, source, target)
    if first is None:
        return []

    weights = _edge_weight_map(graph)
    accepted: list[PathResult] = [first]
    candidates_heap: list[tuple[float, tuple[str, ...]]] = []
    candidates_seen: set[tuple[str, ...]] = {first.nodes}

    for _ in range(1, k):
        prev_nodes = accepted[-1].nodes
        for spur_idx in range(len(prev_nodes) - 1):
            spur_node = prev_nodes[spur_idx]
            root_path = prev_nodes[: spur_idx + 1]

            blocked_edges: set[tuple[str, str]] = set()
            for existing in accepted:
                if len(existing.nodes) > spur_idx and existing.nodes[: spur_idx + 1] == root_path:
                    blocked_edges.add((existing.nodes[spur_idx], existing.nodes[spur_idx + 1]))

            blocked_nodes: set[str] = set(root_path[:-1])
            spur_res = dijkstra(
                graph,
                spur_node,
                target,
                blocked_nodes=blocked_nodes,
                blocked_edges=blocked_edges,
            )
            if spur_res is None:
                continue

            total_nodes = root_path[:-1] + spur_res.nodes
            if len(total_nodes) != len(set(total_nodes)):
                continue
            if total_nodes in candidates_seen:
                continue
            candidates_seen.add(total_nodes)
            total_cost = _path_cost(total_nodes, weights)
            heapq.heappush(candidates_heap, (round(total_cost, 12), total_nodes))

        if not candidates_heap:
            break
        _, best_nodes = heapq.heappop(candidates_heap)
        accepted.append(PathResult(cost=_path_cost(best_nodes, weights), nodes=best_nodes))

    return accepted
