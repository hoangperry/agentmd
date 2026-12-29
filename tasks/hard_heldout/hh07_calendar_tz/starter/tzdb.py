"""Timezone DST classification and resolution (incomplete starter)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo


class NonexistentTimeError(ValueError):
    pass


class AmbiguousTimeError(ValueError):
    pass


def get_zone(tz_name: str) -> ZoneInfo:
    return ZoneInfo(tz_name)


def classify_local_time(naive_dt: datetime, tz_name: str) -> str:
    return "normal"  # BUG: ignores DST gaps and folds


def resolve_local_time(
    naive_dt: datetime,
    tz_name: str,
    *,
    nonexistent: str = "shift_forward",
    ambiguous: str = "first",
) -> datetime:
    return naive_dt.replace(tzinfo=get_zone(tz_name))
