"""Timezone-aware recurrence expander (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class RecurringEvent:
    start_local: datetime
    duration_minutes: int
    tz_name: str
    freq: str
    interval: int = 1
    byweekday: tuple[int, ...] = ()
    count: int | None = None
    until_utc: datetime | None = None
    exdates_local: tuple[date | datetime, ...] = ()


def expand_occurrences(
    event: RecurringEvent,
    *,
    window_start_utc: datetime,
    window_end_utc: datetime,
    nonexistent: str = "shift_forward",
    ambiguous: str = "first",
) -> list[tuple[datetime, datetime]]:
    raise NotImplementedError("expand_occurrences not implemented")
