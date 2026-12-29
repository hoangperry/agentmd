"""Lease expiration and backoff scheduler (incomplete starter)."""

from __future__ import annotations

from typing import Any

from queue import JobQueue


def compute_backoff(attempts: int, base_backoff_sec: float = 1.0) -> float:
    return base_backoff_sec


def reclaim_and_count(queue: JobQueue, *, now: float | None = None) -> dict[str, Any]:
    ids = queue.reclaim_expired(now=now)
    return {"reclaimed_ids": ids, "reclaimed_count": len(ids)}
