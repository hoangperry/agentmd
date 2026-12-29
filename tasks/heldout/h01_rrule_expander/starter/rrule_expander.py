"""Starter implementation for h01_rrule_expander (incomplete/buggy)."""

from __future__ import annotations

from datetime import date, timedelta


def expand_rrule(rrule: str, dtstart: str, *, max_occurrences: int = 1000) -> list[str]:
    parts = dict(item.split("=", 1) for item in rrule.replace("RRULE:", "").split(";") if item)
    freq = parts["FREQ"]
    interval = int(parts.get("INTERVAL", "1"))
    count = int(parts.get("COUNT", str(max_occurrences)))
    cur = date.fromisoformat(dtstart)
    out: list[str] = []
    for _ in range(count):
        out.append(cur.isoformat())
        if freq == "DAILY":
            cur += timedelta(days=interval)
        elif freq == "WEEKLY":
            cur += timedelta(weeks=interval)
        elif freq == "MONTHLY":
            m = cur.month - 1 + interval
            y = cur.year + m // 12
            m = m % 12 + 1
            cur = date(y, m, cur.day)
        elif freq == "YEARLY":
            cur = date(cur.year + interval, cur.month, cur.day)
    return out
