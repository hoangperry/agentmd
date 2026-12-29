"""Reference implementation: timezone-aware wall-clock recurrence expander."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from tzdb import classify_local_time, get_zone, resolve_local_time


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

    def __post_init__(self) -> None:
        if self.start_local.tzinfo is not None:
            raise ValueError("start_local must be a naive datetime")
        if self.duration_minutes <= 0:
            raise ValueError("duration_minutes must be > 0")
        norm_freq = str(self.freq).upper()
        if norm_freq not in {"DAILY", "WEEKLY"}:
            raise ValueError(f"Unsupported freq: {self.freq!r}")
        if self.interval < 1:
            raise ValueError("interval must be >= 1")
        get_zone(self.tz_name)
        object.__setattr__(self, "freq", norm_freq)
        object.__setattr__(self, "byweekday", tuple(self.byweekday))
        object.__setattr__(self, "exdates_local", tuple(self.exdates_local))


def _is_excluded(cand_local: datetime, exdates: tuple[date | datetime, ...]) -> bool:
    for ex in exdates:
        if isinstance(ex, datetime):
            if cand_local == ex:
                return True
        elif isinstance(ex, date):
            if cand_local.date() == ex:
                return True
    return False


def _iter_candidate_locals(event: RecurringEvent, max_local_date: date) -> list[datetime]:
    wall_time: time = event.start_local.time()
    start_date: date = event.start_local.date()
    cands: list[datetime] = []

    if event.freq == "DAILY":
        cur = start_date
        while cur <= max_local_date:
            cands.append(datetime.combine(cur, wall_time))
            cur += timedelta(days=event.interval)
    else:
        weekdays = sorted(set(event.byweekday)) if event.byweekday else [start_date.weekday()]
        # Anchor week at Monday of start_date's week
        week_monday = start_date - timedelta(days=start_date.weekday())
        while week_monday <= max_local_date:
            for wd in weekdays:
                cand_d = week_monday + timedelta(days=wd)
                if cand_d < start_date or cand_d > max_local_date:
                    continue
                cands.append(datetime.combine(cand_d, wall_time))
            week_monday += timedelta(days=7 * event.interval)

    return cands


def expand_occurrences(
    event: RecurringEvent,
    *,
    window_start_utc: datetime,
    window_end_utc: datetime,
    nonexistent: str = "shift_forward",
    ambiguous: str = "first",
) -> list[tuple[datetime, datetime]]:
    if nonexistent not in {"shift_forward", "skip", "raise"}:
        raise ValueError(f"Invalid nonexistent policy: {nonexistent!r}")
    if window_start_utc.tzinfo is None or window_end_utc.tzinfo is None:
        raise ValueError("Window bounds must be timezone-aware")

    win_s = window_start_utc.astimezone(timezone.utc)
    win_e = window_end_utc.astimezone(timezone.utc)
    tz = get_zone(event.tz_name)

    # Local date upper bound with generous +2 day buffer for UTC offset & DST
    max_local_date = win_e.astimezone(tz).date() + timedelta(days=2)
    if event.until_utc is not None:
        until_local_date = event.until_utc.astimezone(tz).date() + timedelta(days=2)
        if until_local_date < max_local_date:
            max_local_date = until_local_date

    dur = timedelta(minutes=event.duration_minutes)
    out: list[tuple[datetime, datetime]] = []
    emitted_count = 0

    for cand_local in _iter_candidate_locals(event, max_local_date):
        if _is_excluded(cand_local, event.exdates_local):
            continue

        kind = classify_local_time(cand_local, event.tz_name)
        if kind == "nonexistent" and nonexistent == "skip":
            continue

        resolved = resolve_local_time(
            cand_local,
            event.tz_name,
            nonexistent="shift_forward" if nonexistent == "skip" else nonexistent,
            ambiguous=ambiguous,
        )
        start_utc = resolved.astimezone(timezone.utc)
        if event.until_utc is not None and start_utc > event.until_utc.astimezone(timezone.utc):
            break

        emitted_count += 1
        end_utc = start_utc + dur
        if end_utc > win_s and start_utc < win_e:
            out.append((start_utc, end_utc))

        if event.count is not None and emitted_count >= event.count:
            break

    out.sort(key=lambda pair: (pair[0], pair[1]))
    return out
