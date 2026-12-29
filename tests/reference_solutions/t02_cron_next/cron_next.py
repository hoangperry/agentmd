"""Reference solution for t02_cron_next."""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone


def _parse_int(text: str) -> int:
    if not text or not text.isdigit():
        raise ValueError(f"Invalid integer token: {text!r}")
    return int(text)


def _parse_field(field: str, lo: int, hi: int, *, is_dow: bool = False) -> list[int]:
    if not field:
        raise ValueError("Empty cron field")
    values: set[int] = set()
    for part in field.split(","):
        if not part:
            raise ValueError(f"Empty list item in field: {field!r}")
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = _parse_int(step_str)
            if step <= 0:
                raise ValueError(f"Step must be > 0 in {part!r}")
        else:
            base = part
            step = 1

        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a_str, b_str = base.split("-", 1)
            start, end = _parse_int(a_str), _parse_int(b_str)
            if start < lo or end > hi or start > end:
                raise ValueError(f"Invalid range {base!r} for bounds [{lo}, {hi}]")
        else:
            val = _parse_int(base)
            if val < lo or val > hi:
                raise ValueError(f"Value {val} out of bounds [{lo}, {hi}]")
            if "/" in part:
                start, end = val, hi
            else:
                start, end = val, val

        for v in range(start, end + 1, step):
            values.add(0 if (is_dow and v == 7) else v)

    if not values:
        raise ValueError(f"Field matched no values: {field!r}")
    return sorted(values)


def _parse_utc_iso(after_iso: str) -> datetime:
    if not isinstance(after_iso, str) or not after_iso.strip():
        raise ValueError("after_iso must be a non-empty string")
    raw = after_iso.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt


def next_run(expr: str, after_iso: str) -> str:
    if not isinstance(expr, str):
        raise ValueError("Cron expression must be a string")
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError(f"Expected 5 cron fields, got {len(parts)}")

    min_f, hour_f, dom_f, mon_f, dow_f = parts
    minutes = _parse_field(min_f, 0, 59)
    hours = _parse_field(hour_f, 0, 23)
    doms = set(_parse_field(dom_f, 1, 31))
    months = _parse_field(mon_f, 1, 12)
    dows = set(_parse_field(dow_f, 0, 7, is_dow=True))

    dom_restricted = dom_f != "*"
    dow_restricted = dow_f != "*"

    base_dt = _parse_utc_iso(after_iso)
    cur = base_dt.replace(second=0, microsecond=0) + timedelta(minutes=1)
    max_year = cur.year + 28  # Covers century non-leap year gaps (up to 8 years) + safety margin

    while cur.year <= max_year:
        if cur.month not in months:
            later = [m for m in months if m > cur.month]
            if later:
                cur = cur.replace(month=later[0], day=1, hour=0, minute=0)
            else:
                cur = cur.replace(year=cur.year + 1, month=months[0], day=1, hour=0, minute=0)
            continue

        cron_dow = (cur.weekday() + 1) % 7
        dom_match = cur.day in doms
        dow_match = cron_dow in dows
        if dom_restricted and dow_restricted:
            day_ok = dom_match or dow_match
        else:
            day_ok = dom_match and dow_match

        if not day_ok:
            days_in_month = calendar.monthrange(cur.year, cur.month)[1]
            if cur.day < days_in_month:
                cur = cur.replace(day=cur.day + 1, hour=0, minute=0)
            else:
                if cur.month == 12:
                    cur = cur.replace(year=cur.year + 1, month=1, day=1, hour=0, minute=0)
                else:
                    cur = cur.replace(month=cur.month + 1, day=1, hour=0, minute=0)
            continue

        if cur.hour not in hours:
            later_h = [h for h in hours if h > cur.hour]
            if later_h:
                cur = cur.replace(hour=later_h[0], minute=0)
            else:
                cur = (cur + timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if cur.minute not in minutes:
            later_m = [m for m in minutes if m > cur.minute]
            if later_m:
                cur = cur.replace(minute=later_m[0])
            else:
                cur = (cur + timedelta(hours=1)).replace(minute=0)
            continue

        return cur.strftime("%Y-%m-%dT%H:%M:00Z")

    raise ValueError(f"Impossible cron schedule (no valid run within 28 years): {expr!r}")
