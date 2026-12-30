"""DST-aware cron scheduler (starter stub)."""

from __future__ import annotations

from datetime import datetime


def next_runs(
    expr: str,
    start: datetime,
    count: int,
    *,
    tz_name: str = "UTC",
    gap_policy: str = "skip",
) -> list[datetime]:
    raise NotImplementedError("next_runs not implemented")
