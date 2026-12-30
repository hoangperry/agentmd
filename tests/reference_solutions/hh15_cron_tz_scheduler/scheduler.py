"""DST-aware IANA ZoneInfo next-N cron scheduler."""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from parser import CronSpec, parse_cron


def _date_matches(d: date, spec: CronSpec) -> bool:
    if d.month not in spec.months:
        return False
    cron_dow = (d.weekday() + 1) % 7  # Sun=0..Sat=6
    dom_ok = d.day in spec.days
    dow_ok = cron_dow in spec.weekdays
    if not spec.dom_wildcard and not spec.dow_wildcard:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def _resolve_local_wall_time(
    d: date,
    hour: int,
    minute: int,
    tz: ZoneInfo,
    gap_policy: str,
) -> datetime | None:
    """Resolve a local wall-clock (d, hour, minute) in `tz`.

    - Normal time: returns exact local datetime.
    - Ambiguous fall-back fold: returns fold=0 (first occurrence) ONLY.
    - Nonexistent spring-forward gap: returns None for 'skip', or first valid
      post-gap local instant for 'shift_forward'.
    """
    cand = datetime(d.year, d.month, d.day, hour, minute, 0, 0, tzinfo=tz, fold=0)
    # Round-trip through UTC to detect nonexistent gap wall times
    roundtrip = cand.astimezone(timezone.utc).astimezone(tz)
    if (
        roundtrip.year == d.year
        and roundtrip.month == d.month
        and roundtrip.day == d.day
        and roundtrip.hour == hour
        and roundtrip.minute == minute
    ):
        # Valid wall time (either normal or fold=0 of an ambiguous time)
        return cand

    # Nonexistent gap time!
    if gap_policy == "skip":
        return None

    # Find exact first valid minute immediately after the spring-forward transition
    # Binary search between cand_utc_before and roundtrip_utc in seconds
    # Simpler and exact: step back to find the transition boundary on the UTC timeline
    hi_utc = roundtrip.astimezone(timezone.utc)
    lo_utc = hi_utc - timedelta(hours=3)
    lo_s = int(lo_utc.timestamp())
    hi_s = int(hi_utc.timestamp())
    target_wall = (d.year, d.month, d.day, hour, minute, 0)
    while lo_s < hi_s:
        mid_s = (lo_s + hi_s) // 2
        mid_local = datetime.fromtimestamp(mid_s, tz=timezone.utc).astimezone(tz)
        mid_wall = (
            mid_local.year,
            mid_local.month,
            mid_local.day,
            mid_local.hour,
            mid_local.minute,
            mid_local.second,
        )
        if mid_wall < target_wall:
            lo_s = mid_s + 1
        else:
            hi_s = mid_s
    return datetime.fromtimestamp(lo_s, tz=timezone.utc).astimezone(tz)


def next_runs(
    expr: str,
    start: datetime,
    count: int,
    *,
    tz_name: str = "UTC",
    gap_policy: str = "skip",
) -> list[datetime]:
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("start datetime must be timezone-aware")
    if count < 0:
        raise ValueError("count must be >= 0")
    if gap_policy not in {"skip", "shift_forward"}:
        raise ValueError(f"Invalid gap_policy: {gap_policy!r}")
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Invalid IANA timezone: {tz_name!r}") from exc

    spec = parse_cron(expr)
    if count == 0:
        return []

    start_utc_ts = start.astimezone(timezone.utc).timestamp()
    start_local = start.astimezone(tz)
    cur_date = start_local.date()

    sorted_months = sorted(spec.months)
    sorted_hours = sorted(spec.hours)
    sorted_minutes = sorted(spec.minutes)

    results: list[datetime] = []
    seen_utc: set[float] = set()
    max_year = cur_date.year + 100

    while len(results) < count and cur_date.year <= max_year:
        # Fast month jump
        if cur_date.month not in spec.months:
            next_months = [m for m in sorted_months if m > cur_date.month]
            if next_months:
                cur_date = date(cur_date.year, next_months[0], 1)
            else:
                cur_date = date(cur_date.year + 1, sorted_months[0], 1)
            continue

        # Fast check if this month can match any day at all (e.g. Feb 29 on non-leap year)
        days_in_month = calendar.monthrange(cur_date.year, cur_date.month)[1]
        if not spec.dom_wildcard and spec.dow_wildcard and all(d > days_in_month for d in spec.days):
            if cur_date.month == 12:
                cur_date = date(cur_date.year + 1, 1, 1)
            else:
                cur_date = date(cur_date.year, cur_date.month + 1, 1)
            continue

        if not _date_matches(cur_date, spec):
            cur_date += timedelta(days=1)
            continue

        # Evaluate all scheduled (hour, minute) pairs on this matching local date
        day_candidates: list[datetime] = []
        for h in sorted_hours:
            for m in sorted_minutes:
                resolved = _resolve_local_wall_time(cur_date, h, m, tz, gap_policy)
                if resolved is None:
                    continue
                ts = resolved.astimezone(timezone.utc).timestamp()
                if ts > start_utc_ts and ts not in seen_utc:
                    seen_utc.add(ts)
                    day_candidates.append(resolved)

        day_candidates.sort(key=lambda dt: dt.astimezone(timezone.utc).timestamp())
        for dt in day_candidates:
            results.append(dt)
            if len(results) >= count:
                break

        cur_date += timedelta(days=1)

    return results
