"""Multi-participant meeting overlap finder (incomplete starter)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from recurrence import RecurringEvent


@dataclass(frozen=True)
class ParticipantSchedule:
    name: str
    tz_name: str
    work_start_hour: int = 9
    work_end_hour: int = 17
    work_days: tuple[int, ...] = (0, 1, 2, 3, 4)
    busy_utc: tuple[tuple[datetime, datetime], ...] = ()
    recurring_busy: tuple[RecurringEvent, ...] = ()


def subtract_intervals(
    base: Sequence[tuple[datetime, datetime]],
    busy: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    raise NotImplementedError("subtract_intervals not implemented")


def intersect_intervals(
    a: Sequence[tuple[datetime, datetime]],
    b: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    raise NotImplementedError("intersect_intervals not implemented")


def find_common_free_slots(
    participants: Sequence[ParticipantSchedule],
    *,
    window_start_utc: datetime,
    window_end_utc: datetime,
    min_duration_minutes: int = 30,
) -> list[tuple[datetime, datetime]]:
    raise NotImplementedError("find_common_free_slots not implemented")
