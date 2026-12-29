"""Build DAG and topological scheduler (incomplete starter)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path


class CycleError(ValueError):
    def __init__(self, cycle: list[str]) -> None:
        self.cycle = cycle
        super().__init__(f"Cycle detected: {' -> '.join(cycle)}")


@dataclass(frozen=True)
class Target:
    name: str
    deps: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    command: tuple[str, ...] = ()
    action: Callable[[Path], None] | None = None


class BuildGraph:
    def __init__(self) -> None:
        self._targets: dict[str, Target] = {}

    def add_target(self, target: Target) -> None:
        self._targets[target.name] = target

    def get_target(self, name: str) -> Target:
        return self._targets[name]

    def subgraph(self, targets: Sequence[str] | None = None) -> set[str]:
        return set(self._targets.keys())

    def topo_levels(self, targets: Sequence[str] | None = None) -> list[list[str]]:
        # BUG: does not sort by dependencies or detect cycles
        return [sorted(self._targets.keys())]
