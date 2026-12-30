"""Parallel DAG runner with caching and failure propagation (starter stub)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any


def run_pipeline(
    pipeline: dict[str, Any],
    *,
    workdir: Path,
    cache_dir: Path,
    targets: Sequence[str] | None = None,
    jobs: int = 1,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    raise NotImplementedError("run_pipeline not implemented")
