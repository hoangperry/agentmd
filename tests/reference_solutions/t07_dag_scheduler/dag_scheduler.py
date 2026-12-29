"""Reference solution for t07_dag_scheduler."""

from __future__ import annotations

import heapq


def _validate_and_build(
    tasks: dict[str, list[str]],
) -> tuple[dict[str, set[str]], dict[str, list[str]]]:
    deps_map: dict[str, set[str]] = {}
    dependents: dict[str, list[str]] = {tid: [] for tid in tasks}

    for tid, raw_deps in tasks.items():
        unique_deps = set(raw_deps)
        if tid in unique_deps:
            raise ValueError(f"Dependency cycle detected (self-loop on {tid!r})")
        for dep in unique_deps:
            if dep not in tasks:
                raise ValueError(f"Task {tid!r} references unknown dependency {dep!r}")
            dependents[dep].append(tid)
        deps_map[tid] = unique_deps

    return deps_map, dependents


def schedule(
    tasks: dict[str, list[str]],
    priorities: dict[str, int] | None = None,
) -> list[str]:
    if not tasks:
        return []

    prios = priorities or {}
    deps_map, dependents = _validate_and_build(tasks)
    in_degree = {tid: len(deps) for tid, deps in deps_map.items()}

    heap: list[tuple[int, str]] = [
        (-int(prios.get(tid, 0)), tid) for tid, deg in in_degree.items() if deg == 0
    ]
    heapq.heapify(heap)

    order: list[str] = []
    while heap:
        _, current = heapq.heappop(heap)
        order.append(current)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(heap, (-int(prios.get(nxt, 0)), nxt))

    if len(order) != len(tasks):
        raise ValueError("Dependency cycle detected in task graph")
    return order


def schedule_levels(
    tasks: dict[str, list[str]],
    priorities: dict[str, int] | None = None,
) -> list[list[str]]:
    if not tasks:
        return []

    prios = priorities or {}
    deps_map, dependents = _validate_and_build(tasks)
    in_degree = {tid: len(deps) for tid, deps in deps_map.items()}

    ready = sorted(
        (tid for tid, deg in in_degree.items() if deg == 0),
        key=lambda tid: (-int(prios.get(tid, 0)), tid),
    )

    levels: list[list[str]] = []
    scheduled_count = 0

    while ready:
        levels.append(ready)
        scheduled_count += len(ready)
        next_ready: list[str] = []
        for current in ready:
            for nxt in dependents[current]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    next_ready.append(nxt)
        ready = sorted(next_ready, key=lambda tid: (-int(prios.get(tid, 0)), tid))

    if scheduled_count != len(tasks):
        raise ValueError("Dependency cycle detected in task graph")
    return levels
