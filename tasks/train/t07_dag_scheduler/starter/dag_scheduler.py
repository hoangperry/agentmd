"""Starter implementation for t07_dag_scheduler (buggy)."""

from __future__ import annotations


def schedule(
    tasks: dict[str, list[str]],
    priorities: dict[str, int] | None = None,
) -> list[str]:
    visited: set[str] = set()
    order: list[str] = []

    def dfs(node: str) -> None:
        if node in visited:
            return
        visited.add(node)
        for dep in tasks.get(node, []):
            dfs(dep)
        order.append(node)

    for tid in tasks:
        dfs(tid)
    return order


def schedule_levels(
    tasks: dict[str, list[str]],
    priorities: dict[str, int] | None = None,
) -> list[list[str]]:
    return [schedule(tasks, priorities)] if tasks else []
