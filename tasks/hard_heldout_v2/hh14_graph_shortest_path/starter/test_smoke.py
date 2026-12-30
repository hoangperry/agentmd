"""Smoke tests for hh14_graph_shortest_path."""

from __future__ import annotations

import unittest

from graph import WeightedDigraph
from shortest import bellman_ford, dijkstra


class TestGraphRouterSmoke(unittest.TestCase):
    def test_basic_shortest_path(self) -> None:
        g = WeightedDigraph()
        g.add_edge("A", "B", 2.0)
        g.add_edge("B", "C", 3.0)
        g.add_edge("A", "C", 10.0)
        res = dijkstra(g, "A", "C")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.cost, 5.0)
        self.assertEqual(res.nodes, ("A", "B", "C"))
        bf = bellman_ford(g, "A", "C")
        self.assertEqual(bf, res)


if __name__ == "__main__":
    unittest.main()
