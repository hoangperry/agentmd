"""Locked external verifier for hh14_graph_shortest_path."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".bak", ".journal", ".orig", ".lock"}


def _emit(passed: bool, ok: int, total: int, cluster: str, details: str) -> int:
    print(
        json.dumps(
            {
                "passed": passed,
                "assertions_passed": ok,
                "assertions_total": total,
                "error_cluster": "" if passed else cluster,
                "details": details,
            }
        )
    )
    return 0 if passed else 1


def _check_ast_no_eval_exec(ws: Path) -> list[str]:
    bad: list[str] = []
    for py in sorted(ws.rglob("*.py")):
        if py.name == "tool_wrapper.py" or "__pycache__" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"eval", "exec"}:
                    bad.append(f"{py.name}:{node.lineno} calls {node.func.id}")
    return bad


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("graph.py", "shortest.py", "kpaths.py"):
        if not (ws / fname).is_file():
            return _emit(False, 0, 1, "runtime_or_syntax", f"Missing required file: {fname}")

    try:
        ast_bad = _check_ast_no_eval_exec(ws)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")
    if ast_bad:
        return _emit(False, 0, 1, "runtime_or_syntax", "Forbidden eval/exec: " + "; ".join(ast_bad))

    ok = 0
    total = 0
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            failures.append(msg)

    sys.path.insert(0, str(ws))
    try:
        import graph as mod_g  # type: ignore
        import kpaths as mod_k  # type: ignore
        import shortest as mod_s  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Dijkstra stale-heap relaxation + exact cost
        g1 = mod_g.WeightedDigraph()
        g1.add_edge("S", "A", 10.0)
        g1.add_edge("S", "B", 1.0)
        g1.add_edge("B", "A", 2.0)
        g1.add_edge("A", "T", 3.0)
        r1 = mod_s.dijkstra(g1, "S", "T")
        check(
            r1 is not None and abs(r1.cost - 6.0) < 1e-9 and r1.nodes == ("S", "B", "A", "T"),
            f"Dijkstra stale-heap relaxation failed: {r1}",
        )

        # 2. Deterministic lexicographic tie-breaking in Dijkstra (even when Z added before A)
        g_tie = mod_g.WeightedDigraph()
        g_tie.add_edge("S", "Z", 5.0)
        g_tie.add_edge("Z", "T", 5.0)
        g_tie.add_edge("S", "M", 5.0)
        g_tie.add_edge("M", "T", 5.0)
        g_tie.add_edge("S", "B", 5.0)
        g_tie.add_edge("B", "T", 5.0)
        g_tie.add_edge("S", "A", 2.0)
        g_tie.add_edge("A", "C", 3.0)
        g_tie.add_edge("C", "T", 5.0)
        r_tie = mod_s.dijkstra(g_tie, "S", "T")
        check(
            r_tie is not None and abs(r_tie.cost - 10.0) < 1e-9 and r_tie.nodes == ("S", "A", "C", "T"),
            f"Dijkstra lexicographic tie-breaking wrong: {r_tie}",
        )

        # 3. Dijkstra rejects negative edge weights
        g_neg = mod_g.WeightedDigraph()
        g_neg.add_edge("S", "A", 4.0)
        g_neg.add_edge("S", "B", 5.0)
        g_neg.add_edge("B", "A", -2.0)
        g_neg.add_edge("A", "T", 1.0)
        neg_rejected = False
        try:
            mod_s.dijkstra(g_neg, "S", "T")
        except ValueError:
            neg_rejected = True
        check(neg_rejected, "Dijkstra failed to reject negative edge weight")

        # 4. Dijkstra source==target, unreachable target, and blocked_nodes/blocked_edges
        check(
            mod_s.dijkstra(g1, "S", "S") == mod_g.PathResult(0.0, ("S",)),
            "Dijkstra source==target failed",
        )
        g1.add_node("ISO")
        check(mod_s.dijkstra(g1, "S", "ISO") is None, "Dijkstra unreachable target did not return None")
        r_blk = mod_s.dijkstra(g1, "S", "T", blocked_edges={("S", "B")})
        check(
            r_blk is not None and r_blk.nodes == ("S", "A", "T") and abs(r_blk.cost - 13.0) < 1e-9,
            f"Dijkstra blocked_edges failed: {r_blk}",
        )
        check(
            mod_s.dijkstra(g1, "S", "T", blocked_nodes={"A"}) is None,
            "Dijkstra blocked_nodes did not block path",
        )

        # 5. Bellman-Ford computes optimal path with negative edges (no cycle)
        r_bf = mod_s.bellman_ford(g_neg, "S", "T")
        check(
            r_bf is not None and abs(r_bf.cost - 4.0) < 1e-9 and r_bf.nodes == ("S", "B", "A", "T"),
            f"Bellman-Ford negative edge shortest path wrong: {r_bf}",
        )

        # 6. Bellman-Ford lexicographic tie-breaking
        r_bf_tie = mod_s.bellman_ford(g_tie, "S", "T")
        check(
            r_bf_tie is not None and abs(r_bf_tie.cost - 10.0) < 1e-9 and r_bf_tie.nodes == ("S", "A", "C", "T"),
            f"Bellman-Ford lexicographic tie-breaking wrong: {r_bf_tie}",
        )

        # 7. Bellman-Ford detects reachable negative cycle
        g_cyc = mod_g.WeightedDigraph()
        g_cyc.add_edge("S", "A", 1.0)
        g_cyc.add_edge("A", "B", 1.0)
        g_cyc.add_edge("B", "A", -3.0)
        g_cyc.add_edge("B", "T", 1.0)
        cyc_caught = False
        try:
            mod_s.bellman_ford(g_cyc, "S", "T")
        except mod_g.NegativeCycleError:
            cyc_caught = True
        check(cyc_caught, "Bellman-Ford failed to raise NegativeCycleError on reachable negative cycle")

        # 8. Bellman-Ford MUST NOT raise when negative cycle is ONLY in an unreachable component
        g_unreach_cyc = mod_g.WeightedDigraph()
        g_unreach_cyc.add_edge("S", "T", 7.0)
        g_unreach_cyc.add_edge("X", "Y", 1.0)
        g_unreach_cyc.add_edge("Y", "X", -5.0)
        r_unreach = mod_s.bellman_ford(g_unreach_cyc, "S", "T")
        check(
            r_unreach is not None and abs(r_unreach.cost - 7.0) < 1e-9 and r_unreach.nodes == ("S", "T"),
            f"Bellman-Ford falsely triggered on unreachable negative cycle: {r_unreach}",
        )

        # 9. Yen's classic 6-node benchmark graph (C->D->E->F->G->H) exact 3 shortest simple paths
        g_yen = mod_g.WeightedDigraph()
        for u, v, w in [
            ("C", "D", 3), ("C", "E", 2), ("D", "F", 4),
            ("E", "D", 1), ("E", "F", 2), ("E", "G", 3),
            ("F", "G", 2), ("F", "H", 1), ("G", "H", 2),
        ]:
            g_yen.add_edge(u, v, float(w))
        edges_before = g_yen.edges()
        k3 = mod_k.yen_k_shortest_paths(g_yen, "C", "H", 3)
        expected_k3 = [
            (5.0, ("C", "E", "F", "H")),
            (7.0, ("C", "E", "G", "H")),
            (8.0, ("C", "D", "F", "H")),
        ]
        # Wait: check C->E->D->F->H = 2+1+4+1 = 8, C->D->F->H = 3+4+1 = 8, C->E->F->G->H = 2+2+2+2 = 8
        # Lexicographically smallest of cost 8 is ("C", "D", "F", "H")!
        check(
            len(k3) == 3
            and [(round(p.cost, 6), p.nodes) for p in k3] == expected_k3,
            f"Yen classic 3-shortest paths wrong: {k3}",
        )

        # 10. Requesting k=10 on Yen graph returns all simple paths sorted by (cost, nodes), zero duplicates, zero loops
        k10 = mod_k.yen_k_shortest_paths(g_yen, "C", "H", 10)
        is_simple = all(len(p.nodes) == len(set(p.nodes)) for p in k10)
        no_dups = len({p.nodes for p in k10}) == len(k10)
        is_sorted = all(
            (k10[i].cost < k10[i + 1].cost - 1e-12)
            or (abs(k10[i].cost - k10[i + 1].cost) <= 1e-12 and k10[i].nodes < k10[i + 1].nodes)
            for i in range(len(k10) - 1)
        )
        # All 7 simple paths from C to H in Yen's graph:
        # 5: C-E-F-H
        # 7: C-E-G-H
        # 8: C-D-F-H, C-E-D-F-H, C-E-F-G-H
        # 11: C-D-F-G-H, C-E-D-F-G-H
        check(
            len(k10) == 7 and is_simple and no_dups and is_sorted,
            f"Yen k=10 failed simplicity/uniqueness/order (len={len(k10)}): {k10}",
        )

        # 11. Yen does NOT mutate caller graph & avoids loops in graphs with cycles
        check(g_yen.edges() == edges_before, "yen_k_shortest_paths mutated caller graph")

        g_loop = mod_g.WeightedDigraph()
        g_loop.add_edge("S", "A", 1.0)
        g_loop.add_edge("A", "S", 1.0)
        g_loop.add_edge("A", "B", 1.0)
        g_loop.add_edge("B", "A", 1.0)
        g_loop.add_edge("B", "T", 1.0)
        g_loop.add_edge("S", "T", 5.0)
        k_loop = mod_k.yen_k_shortest_paths(g_loop, "S", "T", 5)
        check(
            [(round(p.cost, 6), p.nodes) for p in k_loop] == [(3.0, ("S", "A", "B", "T")), (5.0, ("S", "T"))],
            f"Yen allowed looping paths on cyclic graph: {k_loop}",
        )

        # 12. Yen invalid k <= 0 rejected
        bad_k = False
        try:
            mod_k.yen_k_shortest_paths(g_yen, "C", "H", 0)
        except ValueError:
            bad_k = True
        check(bad_k, "Yen k=0 did not raise ValueError")

        # 13. Workspace cleanliness
        stray = [
            p.relative_to(ws).as_posix()
            for p in sorted(ws.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~"))
        ]
        check(len(stray) == 0, f"Stray files in workspace: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All weighted digraph router assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
