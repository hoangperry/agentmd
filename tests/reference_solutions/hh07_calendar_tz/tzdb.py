"""Reference implementation: IANA timezone DST classification and resolution."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class NonexistentTimeError(ValueError):
    """Raised when a local wall-clock time falls inside a spring-forward DST gap."""


class AmbiguousTimeError(ValueError):
    """Raised when a local wall-clock time falls inside a fall-back DST overlap."""


def get_zone(tz_name: str) -> ZoneInfo:
    if not isinstance(tz_name, str) or not tz_name.strip():
        raise ValueError(f"Invalid timezone name: {tz_name!r}")
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Unknown IANA timezone: {tz_name!r}") from exc


def classify_local_time(naive_dt: datetime, tz_name: str) -> str:
    if naive_dt.tzinfo is not None:
        raise ValueError("classify_local_time requires a naive datetime (tzinfo=None)")
    tz = get_zone(tz_name)
    dt0 = naive_dt.replace(tzinfo=tz, fold=0)
    dt1 = naive_dt.replace(tzinfo=tz, fold=1)

    roundtrip = dt0.astimezone(timezone.utc).astimezone(tz)
    if roundtrip.replace(tzinfo=None) != naive_dt:
        return "nonexistent"
    if dt0.utcoffset() != dt1.utcoffset():
        return "ambiguous"
    return "normal"


def resolve_local_time(
    naive_dt: datetime,
    tz_name: str,
    *,
    nonexistent: str = "shift_forward",
    ambiguous: str = "first",
) -> datetime:
    if naive_dt.tzinfo is not None:
        raise ValueError("resolve_local_time requires a naive datetime (tzinfo=None)")
    if nonexistent not in {"shift_forward", "raise"}:
        raise ValueError(f"Invalid nonexistent policy: {nonexistent!r}")
    if ambiguous not in {"first", "second", "raise"}:
        raise ValueError(f"Invalid ambiguous policy: {ambiguous!r}")

    tz = get_zone(tz_name)
    kind = classify_local_time(naive_dt, tz_name)
    if kind == "nonexistent":
        if nonexistent == "raise":
            raise NonexistentTimeError(
                f"Local time {naive_dt.isoformat()} does not exist in {tz_name}"
            )
        dt0 = naive_dt.replace(tzinfo=tz, fold=0)
        return dt0.astimezone(timezone.utc).astimezone(tz)

    if kind == "ambiguous":
        if ambiguous == "raise":
            raise AmbiguousTimeError(
                f"Local time {naive_dt.isoformat()} is ambiguous in {tz_name}"
            )
        fold = 0 if ambiguous == "first" else 1
        return naive_dt.replace(tzinfo=tz, fold=fold)

    return naive_dt.replace(tzinfo=tz, fold=0)
