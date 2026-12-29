"""Locked external verifier for t07_dag_scheduler."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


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


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    target = ws / "dag_scheduler.py"
    if not target.is_file():
        return _emit(False, 0, 1, "runtime_or_syntax", "dag_scheduler.py not found")

    spec = importlib.util.spec_from_file_location("dag_scheduler", target)
    if spec is None or spec.loader is None:
        return _emit(False, 0, 1, "runtime_or_syntax", "Failed to load module")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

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

    try:
        # 1. Priority + lexicographical tie-breaking (Kahn priority queue)
        graph = {
            "a": [],
            "b": [],
            "c": ["a"],
            "d": ["a"],
            "e": ["b", "c"],
        }
        prios = {"a": 10, "b": 5, "c": 20, "d": 20, "e": 1}
        # Ready: a(10), b(5) -> pick a; unlocks c(20), d(20) -> pick c (lex < d), then d, then b, then e!
        order = mod.schedule(graph, prios)
        check(order == ["a", "c", "d", "b", "e"], f"Priority schedule wrong: {order}")

        # 2. Parallel batch levels with per-level priority sorting
        levels = mod.schedule_levels(graph, prios)
        check(
            levels == [["a", "b"], ["c", "d"], ["e"]],
            f"schedule_levels wrong: {levels}",
        )

        # 3. Duplicate dependency entries handled properly
        dup_graph = {"a": [], "b": ["a", "a"]}
        check(mod.schedule(dup_graph) == ["a", "b"], "Duplicate dep handling failed")
        check(mod.schedule_levels(dup_graph) == [["a"], ["b"]], "Duplicate dep levels failed")

        # 4. Cycle detection raises ValueError mentioning cycle
        for cyc_name, cyc_g in [
            ("self-loop", {"a": ["a"]}),
            ("3-cycle", {"a": ["b"], "b": ["c"], "c": ["a"], "d": []}),
        ]:
            raised = False
            try:
                mod.schedule(cyc_g)
            except ValueError as exc:
                raised = "cycle" in str(exc).lower()
            check(raised, f"Did not raise ValueError mentioning cycle for {cyc_name}")

        # 5. schedule_levels also rejects cycles
        raised_lvl = False
        try:
            mod.schedule_levels({"x": ["y"], "y": ["x"]})
        except ValueError:
            raised_lvl = True
        check(raised_lvl, "schedule_levels failed to reject cycle")

        # 6. Unknown dependency rejected
        raised_unk = False
        try:
            mod.schedule({"a": ["missing_dep"]})
        except ValueError:
            raised_unk = True
        check(raised_unk, "Unknown dependency was not rejected")

        # 7. Empty graph
        check(mod.schedule({}) == [] and mod.schedule_levels({}) == [], "Empty graph failed")

        # 8. Input dicts not mutated
        snap = {k: list(v) for k, v in graph.items()}
        mod.schedule(graph, prios)
        check(graph == snap, "Input tasks dict was mutated")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        return _emit(False, ok, total, "spec_edge_case", "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All dag_scheduler assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
