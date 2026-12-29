"""Multi-worker executor (incomplete starter)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from queue import Job, JobQueue


def run_worker_once(
    queue: JobQueue,
    worker_id: str,
    handler: Callable[[Job], None],
    *,
    lease_sec: float = 30.0,
    now: float | None = None,
) -> str:
    raise NotImplementedError("run_worker_once not implemented")


def run_concurrent_workers(
    db_path: str | Path,
    num_workers: int,
    handler: Callable[[Job], None],
    *,
    lease_sec: float = 30.0,
    base_backoff_sec: float = 0.01,
) -> dict[str, int]:
    raise NotImplementedError("run_concurrent_workers not implemented")
