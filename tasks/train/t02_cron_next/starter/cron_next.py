"""Starter implementation for t02_cron_next (incomplete/buggy)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _parse_field(token: str, lo: int, hi: int) -> set[int]:
    if token == "*":
        return set(range(lo, hi + 1))
    if token.startswith("*/"):
        step = int(token[2:])
        return set(range(lo, hi + 1, step))
    out: set[int] = set()
    for part in token.split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return out


def next_run(expr: str, after_iso: str) -> str:
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("Expected 5 fields")
    mins = _parse_field(fields[0], 0, 59)
    hours = _parse_field(fields[1], 0, 23)
    doms = _parse_field(fields[2], 1, 31)
    months = _parse_field(fields[3], 1, 12)
    dows = _parse_field(fields[4], 0, 6)

    dt = datetime.fromisoformat(after_iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    dt = dt.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(60 * 24 * 366):
        cron_dow = (dt.weekday() + 1) % 7
        if (
            dt.month in months
            and dt.day in doms
            and cron_dow in dows
            and dt.hour in hours
            and dt.minute in mins
        ):
            return dt.strftime("%Y-%m-%dT%H:%M:00Z")
        dt += timedelta(minutes=1)
    raise ValueError("No matching time found")
