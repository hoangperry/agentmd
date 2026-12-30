"""DAG loader, variable expansion, and topological sorting (starter stub)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


class TaskConfigError(ValueError):
    """Raised on invalid pipeline config or variable errors."""


class CycleError(ValueError):
    """Raised when the task dependency graph contains a cycle."""


def expand_vars(template: str, variables: Mapping[str, str], *, max_depth: int = 10) -> str:
    # BUG: no escaping, no nested expansion, no undefined var check
    out = template
    for k, v in variables.items():
        out = out.replace("${" + k + "}", v)
    return out


def load_pipeline(config_path: Path, overrides: Mapping[str, str] | None = None) -> dict[str, Any]:
    raise NotImplementedError("load_pipeline not implemented")


def topological_levels(
    tasks: Mapping[str, Any],
    targets: Sequence[str] | None = None,
) -> list[list[str]]:
    raise NotImplementedError("topological_levels not implemented")
