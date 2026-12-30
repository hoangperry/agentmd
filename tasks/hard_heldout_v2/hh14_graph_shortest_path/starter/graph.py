"""Weighted directed graph data structure (starter)."""

from __future__ import annotations

from dataclasses import dataclass


class NegativeCycleError(ValueError):
    """Raised when a negative-weight cycle is reachable from source."""


@dataclass(frozen=True)
class PathResult:
    cost: float
    nodes: tuple[str, ...]


class WeightedDigraph:
    def __init__(self) -> None:
        self._adj: dict[str, dict[str, float]] = {}

    def add_node(self, node: str) -> None:
        self._adj.setdefault(node, {})

    def add_edge(self, u: str, v: str, weight: float) -> None:
        self._adj.setdefault(u, {})
        self._adj.setdefault(v, {})
        self._adj[u][v] = float(weight)

    def neighbors(self, u: str) -> list[tuple[str, float]]:
        return sorted(self._adj.get(u, {}).items(), key=lambda kv: kv[0])

    def nodes(self) -> set[str]:
        return set(self._adj.keys())

    def edges(self) -> list[tuple[str, str, float]]:
        out: list[tuple[str, str, float]] = []
        for u in sorted(self._adj):
            for v, w in sorted(self._adj[u].items()):
                out.append((u, v, w))
        return out

    def has_negative_edge(self) -> bool:
        return any(w < 0.0 for nbrs in self._adj.values() for w in nbrs.values())
