"""Reference implementation: DAG graph, cycle detection, and topological level scheduling."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path


class CycleError(ValueError):
    def __init__(self, cycle: list[str]) -> None:
        self.cycle = list(cycle)
        super().__init__(f"Dependency cycle detected: {' -> '.join(self.cycle)}")


@dataclass(frozen=True)
class Target:
    name: str
    deps: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    command: tuple[str, ...] = ()
    action: Callable[[Path], None] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Target name must be a non-empty string")
        object.__setattr__(self, "deps", tuple(self.deps))
        object.__setattr__(self, "inputs", tuple(self.inputs))
        object.__setattr__(self, "outputs", tuple(self.outputs))
        object.__setattr__(self, "command", tuple(self.command))


class BuildGraph:
    def __init__(self) -> None:
        self._targets: dict[str, Target] = {}

    def add_target(self, target: Target) -> None:
        if target.name in self._targets:
            raise ValueError(f"Duplicate target name: {target.name!r}")
        self._targets[target.name] = target

    def get_target(self, name: str) -> Target:
        if name not in self._targets:
            raise KeyError(f"Unknown target: {name!r}")
        return self._targets[name]

    def subgraph(self, targets: Sequence[str] | None = None) -> set[str]:
        seeds = list(self._targets.keys()) if targets is None else list(targets)
        for s in seeds:
            if s not in self._targets:
                raise ValueError(f"Unknown target: {s!r}")

        visited: set[str] = set()
        queue: deque[str] = deque(seeds)
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            for dep in self._targets[cur].deps:
                if dep not in self._targets:
                    raise ValueError(f"Target {cur!r} depends on unknown target {dep!r}")
                if dep not in visited:
                    queue.append(dep)
        return visited

    def _find_cycle(self, nodes: set[str]) -> list[str]:
        color: dict[str, int] = {n: 0 for n in nodes}  # 0=white, 1=gray, 2=black
        stack: list[str] = []
        index_in_stack: dict[str, int] = {}

        def dfs(u: str) -> list[str] | None:
            color[u] = 1
            index_in_stack[u] = len(stack)
            stack.append(u)
            for dep in sorted(self._targets[u].deps):
                if dep not in nodes:
                    continue
                if color[dep] == 1:
                    start = index_in_stack[dep]
                    return stack[start:] + [dep]
                if color[dep] == 0:
                    found = dfs(dep)
                    if found is not None:
                        return found
            stack.pop()
            del index_in_stack[u]
            color[u] = 2
            return None

        for node in sorted(nodes):
            if color[node] == 0:
                found = dfs(node)
                if found is not None:
                    return found
        return []

    def topo_levels(self, targets: Sequence[str] | None = None) -> list[list[str]]:
        nodes = self.subgraph(targets)
        if not nodes:
            return []

        indegree: dict[str, int] = {n: 0 for n in nodes}
        dependents: dict[str, list[str]] = {n: [] for n in nodes}

        for n in nodes:
            unique_deps = sorted(set(self._targets[n].deps))
            for dep in unique_deps:
                indegree[n] += 1
                dependents[dep].append(n)

        ready = sorted(n for n, deg in indegree.items() if deg == 0)
        levels: list[list[str]] = []
        scheduled = 0

        while ready:
            levels.append(list(ready))
            scheduled += len(ready)
            next_ready: list[str] = []
            for u in ready:
                for v in dependents[u]:
                    indegree[v] -= 1
                    if indegree[v] == 0:
                        next_ready.append(v)
            ready = sorted(next_ready)

        if scheduled != len(nodes):
            remaining = {n for n, deg in indegree.items() if deg > 0}
            cycle = self._find_cycle(remaining)
            raise CycleError(cycle)

        return levels
