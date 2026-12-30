"""DAG pipeline parser, recursive variable expander, and deterministic Kahn level sorter."""

from __future__ import annotations

import json
import re
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_ESCAPE_SENTINEL = "\x00ESC_OPEN\x00"


class TaskConfigError(ValueError):
    """Raised on invalid pipeline config, unknown deps/targets, or variable errors."""


class CycleError(ValueError):
    """Raised when the task dependency graph contains a cycle."""


def expand_vars(template: str, variables: Mapping[str, str], *, max_depth: int = 10) -> str:
    """Expand `${VAR}` recursively with `$${LITERAL}` escaping and cycle/missing checks."""
    if max_depth <= 0:
        raise TaskConfigError("max_depth must be positive")

    current = template
    # Protect escaped $${...} before expansion
    current = re.sub(r"\$\$\{([A-Za-z_][A-Za-z0-9_]*)\}", _ESCAPE_SENTINEL + r"\1}", current)

    var_re = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
    for _ in range(max_depth):
        matches = list(var_re.finditer(current))
        if not matches:
            return current.replace(_ESCAPE_SENTINEL, "${")

        def _repl(match: re.Match[str]) -> str:
            key = match.group(1)
            if key not in variables:
                raise TaskConfigError(f"Undefined variable: {key}")
            val = str(variables[key])
            return re.sub(r"\$\$\{([A-Za-z_][A-Za-z0-9_]*)\}", _ESCAPE_SENTINEL + r"\1}", val)

        current = var_re.sub(_repl, current)

    if var_re.search(current):
        raise TaskConfigError(f"Circular or too-deep variable expansion in {template!r}")
    return current.replace(_ESCAPE_SENTINEL, "${")


def load_pipeline(config_path: Path, overrides: Mapping[str, str] | None = None) -> dict[str, Any]:
    path = Path(config_path)
    if not path.is_file():
        raise TaskConfigError(f"Pipeline config not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TaskConfigError(f"Invalid JSON config: {exc}") from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("tasks"), dict):
        raise TaskConfigError("Pipeline config must be a JSON object with a 'tasks' mapping")

    merged_vars: dict[str, str] = {}
    for k, v in (raw.get("vars") or {}).items():
        merged_vars[str(k)] = str(v)
    if overrides:
        for k, v in overrides.items():
            merged_vars[str(k)] = str(v)

    raw_tasks: dict[str, Any] = raw["tasks"]
    expanded_tasks: dict[str, dict[str, Any]] = {}

    for name, spec in raw_tasks.items():
        if not isinstance(spec, dict):
            raise TaskConfigError(f"Task '{name}' definition must be an object")
        deps = [str(d) for d in (spec.get("deps") or [])]
        for dep in deps:
            if dep not in raw_tasks:
                raise TaskConfigError(f"Task '{name}' depends on unknown task '{dep}'")
        raw_cmd = spec.get("command")
        if not isinstance(raw_cmd, list) or not raw_cmd or not all(isinstance(c, str) for c in raw_cmd):
            raise TaskConfigError(f"Task '{name}' must define a non-empty string list 'command'")
        inputs = [expand_vars(str(p), merged_vars) for p in (spec.get("inputs") or [])]
        outputs = [expand_vars(str(p), merged_vars) for p in (spec.get("outputs") or [])]
        command = [expand_vars(str(c), merged_vars) for c in raw_cmd]
        expanded_tasks[str(name)] = {
            "deps": deps,
            "inputs": inputs,
            "outputs": outputs,
            "command": command,
        }

    # Validate DAG acyclicity on full pipeline
    topological_levels(expanded_tasks)
    return {"vars": merged_vars, "tasks": expanded_tasks}


def topological_levels(
    tasks: Mapping[str, Any],
    targets: Sequence[str] | None = None,
) -> list[list[str]]:
    """Compute deterministic lexicographically sorted Kahn execution levels."""
    if targets:
        active: set[str] = set()
        stack = list(targets)
        while stack:
            node = stack.pop()
            if node not in tasks:
                raise TaskConfigError(f"Unknown target task: '{node}'")
            if node in active:
                continue
            active.add(node)
            for dep in tasks[node].get("deps") or []:
                if dep not in tasks:
                    raise TaskConfigError(f"Task '{node}' depends on unknown task '{dep}'")
                stack.append(dep)
    else:
        active = set(tasks.keys())

    in_deg: dict[str, int] = {n: 0 for n in active}
    dependents: dict[str, list[str]] = defaultdict(list)
    for node in active:
        seen_deps: set[str] = set()
        for dep in tasks[node].get("deps") or []:
            if dep in active and dep not in seen_deps:
                seen_deps.add(dep)
                in_deg[node] += 1
                dependents[dep].append(node)

    ready = sorted(n for n, deg in in_deg.items() if deg == 0)
    levels: list[list[str]] = []
    visited = 0

    while ready:
        levels.append(ready)
        visited += len(ready)
        next_ready: list[str] = []
        for node in ready:
            for dep_node in dependents[node]:
                in_deg[dep_node] -= 1
                if in_deg[dep_node] == 0:
                    next_ready.append(dep_node)
        ready = sorted(next_ready)

    if visited != len(active):
        cyclic = sorted(n for n, deg in in_deg.items() if deg > 0)
        raise CycleError(f"Dependency cycle detected involving tasks: {', '.join(cyclic)}")

    return levels
