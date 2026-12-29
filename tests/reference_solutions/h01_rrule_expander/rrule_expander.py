"""Reference solution for h01_rrule_expander."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

_VALID_FREQS = {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}
_VALID_KEYS = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY"}
_DAY_TO_IDX = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _parse_date(text: str) -> date:
    raw = text.strip()
    if len(raw) == 8 and raw.isdigit():
        return date(int(raw[0:4]), int(raw[4:6]), int(raw[6:8]))
    return date.fromisoformat(raw)


def _clamp_date(year: int, month: int, anchor_day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(anchor_day, last_day))


def expand_rrule(rrule: str, dtstart: str, *, max_occurrences: int = 1000) -> list[str]:
    if not isinstance(rrule, str) or not rrule.strip():
        raise ValueError("rrule must be a non-empty string")
    if max_occurrences < 1:
        raise ValueError("max_occurrences must be >= 1")

    start = _parse_date(dtstart)
    raw = rrule.strip()
    if raw.upper().startswith("RRULE:"):
        raw = raw[6:]

    kv: dict[str, str] = {}
    for token in raw.split(";"):
        token = token.strip()
        if not token:
            continue
        if "=" not in token:
            raise ValueError(f"Malformed RRULE token: {token!r}")
        k, v = token.split("=", 1)
        k = k.strip().upper()
        v = v.strip().upper()
        if k not in _VALID_KEYS:
            raise ValueError(f"Unsupported RRULE key: {k!r}")
        if k in kv:
            raise ValueError(f"Duplicate RRULE key: {k!r}")
        kv[k] = v

    freq = kv.get("FREQ")
    if freq not in _VALID_FREQS:
        raise ValueError(f"Invalid or missing FREQ: {freq!r}")

    if "COUNT" in kv and "UNTIL" in kv:
        raise ValueError("RFC 5545 forbids specifying both COUNT and UNTIL")

    interval = int(kv["INTERVAL"]) if "INTERVAL" in kv else 1
    if interval < 1:
        raise ValueError("INTERVAL must be >= 1")

    count: int | None = None
    if "COUNT" in kv:
        count = int(kv["COUNT"])
        if count < 1:
            raise ValueError("COUNT must be >= 1")

    until: date | None = None
    if "UNTIL" in kv:
        until = _parse_date(kv["UNTIL"])
        if until < start:
            return []

    byday: list[int] | None = None
    if "BYDAY" in kv:
        codes = [c.strip() for c in kv["BYDAY"].split(",") if c.strip()]
        if not codes:
            raise ValueError("Empty BYDAY")
        day_indices: set[int] = set()
        for code in codes:
            if code not in _DAY_TO_IDX:
                raise ValueError(f"Invalid BYDAY token: {code!r}")
            day_indices.add(_DAY_TO_IDX[code])
        byday = sorted(day_indices)

    limit = min(count, max_occurrences) if count is not None else max_occurrences
    out: list[str] = []

    if freq == "DAILY":
        cur = start
        while len(out) < limit:
            if until is not None and cur > until:
                break
            if byday is None or cur.weekday() in byday:
                out.append(cur.isoformat())
            cur += timedelta(days=interval)
    elif freq == "WEEKLY":
        target_days = byday if byday is not None else [start.weekday()]
        week_monday = start - timedelta(days=start.weekday())
        step = 0
        while len(out) < limit:
            base_mon = week_monday + timedelta(weeks=step * interval)
            if until is not None and base_mon > until:
                break
            for d_idx in target_days:
                cand = base_mon + timedelta(days=d_idx)
                if cand < start:
                    continue
                if until is not None and cand > until:
                    return out
                out.append(cand.isoformat())
                if len(out) >= limit:
                    break
            step += 1
    elif freq == "MONTHLY":
        anchor_day = start.day
        step = 0
        while len(out) < limit:
            total_months = (start.year * 12 + (start.month - 1)) + step * interval
            y, m0 = divmod(total_months, 12)
            cand = _clamp_date(y, m0 + 1, anchor_day)
            if until is not None and cand > until:
                break
            out.append(cand.isoformat())
            step += 1
    elif freq == "YEARLY":
        anchor_month = start.month
        anchor_day = start.day
        step = 0
        while len(out) < limit:
            cand = _clamp_date(start.year + step * interval, anchor_month, anchor_day)
            if until is not None and cand > until:
                break
            out.append(cand.isoformat())
            step += 1

    return out
