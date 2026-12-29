"""Incremental build executor (incomplete starter)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from graph import BuildGraph


def run_build(
    graph: BuildGraph,
    workspace: Path,
    cache_path: Path,
    targets: Sequence[str] | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    raise NotImplementedError("run_build not implemented")
