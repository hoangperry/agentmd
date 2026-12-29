"""Reference implementation: cross-timezone multi-participant meeting overlap finder."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from recurrence import RecurringEvent, expand_occurrences
from tzdb import get_zone, resolve_local_time


@dataclass(frozen=True)
class ParticipantSchedule:
    name: str
    tz_name: str
    work_start_hour: int = 9
    work_end_hour: int = 17
    work_days: tuple[int, ...] = (0, 1, 2, 3, 4)
    busy_utc: tuple[tuple[datetime, datetime], ...] = ()
    recurring_busy: tuple[RecurringEvent, ...] = ()

    def __post_init__(self) -> None:
        get_zone(self.tz_name)
        if not (0 <= self.work_start_hour < self.work_end_hour <= 24):
            raise ValueError("Invalid working hours range")
        object.__setattr__(self, "work_days", tuple(self.work_days))
        object.__setattr__(self, "busy_utc", tuple(self.busy_utc))
        object.__setattr__(self, "recurring_busy", tuple(self.recurring_busy))


def _normalize_intervals(
    intervals: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    cleaned = [
        (s.astimezone(timezone.utc), e.astimezone(timezone.utc))
        for s, e in intervals
        if s < e
    ]
    if not cleaned:
        return []
    cleaned.sort(key=lambda pair: (pair[0], pair[1]))
    merged: list[tuple[datetime, datetime]] = [cleaned[0]]
    for s, e in cleaned[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def subtract_intervals(
    base: Sequence[tuple[datetime, datetime]],
    busy: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    norm_base = _normalize_intervals(base)
    norm_busy = _normalize_intervals(busy)
    if not norm_base or not norm_busy:
        return norm_base

    result: list[tuple[datetime, datetime]] = []
    for bs, be in norm_base:
        cur_start = bs
        for xs, xe in norm_busy:
            if xe <= cur_start:
                continue
            if xs >= be:
                break
            if xs > cur_start:
                result.append((cur_start, xs))
            cur_start = max(cur_start, xe)
            if cur_start >= be:
                break
        if cur_start < be:
            result.append((cur_start, be))
    return result


def intersect_intervals(
    a: Sequence[tuple[datetime, datetime]],
    b: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    na = _normalize_intervals(a)
    nb = _normalize_intervals(b)
    i = j = 0
    out: list[tuple[datetime, datetime]] = []
    while i < len(na) and j < len(nb):
        s = max(na[i][0], nb[j][0])
        e = min(na[i][1], nb[j][1])
        if s < e:
            out.append((s, e))
        if na[i][1] < nb[j][1]:
            i += 1
        else:
            j += 1
    return out


def _participant_free_utc(
    p: ParticipantSchedule,
    win_s: datetime,
    win_e: datetime,
) -> list[tuple[datetime, datetime]]:
    tz = get_zone(p.tz_name)
    start_date = win_s.astimezone(tz).date() - timedelta(days=1)
    end_date = win_e.astimezone(tz).date() + timedelta(days=1)

    work_intervals: list[tuple[datetime, datetime]] = []
    cur_d = start_date
    work_day_set = set(p.work_days)
    while cur_d <= end_date:
        if cur_d.weekday() in work_day_set:
            ws_local = datetime.combine(cur_d, time(p.work_start_hour, 0))
            if p.work_end_hour == 24:
                we_local = datetime.combine(cur_d + timedelta(days=1), time(0, 0))
            else:
                we_local = datetime.combine(cur_d, time(p.work_end_hour, 0))
            ws_utc = resolve_local_time(ws_local, p.tz_name).astimezone(timezone.utc)
            we_utc = resolve_local_time(we_local, p.tz_name).astimezone(timezone.utc)
            if ws_utc < we_utc:
                work_intervals.append((ws_utc, we_utc))
        cur_d += timedelta(days=1)

    # Clip to [win_s, win_e)
    clipped = intersect_intervals(work_intervals, [(win_s, win_e)])

    all_busy: list[tuple[datetime, datetime]] = list(p.busy_utc)
    for rev in p.recurring_busy:
        all_busy.extend(
            expand_occurrences(rev, window_start_utc=win_s, window_end_utc=win_e)
        )

    return subtract_intervals(clipped, all_busy)


def find_common_free_slots(
    participants: Sequence[ParticipantSchedule],
    *,
    window_start_utc: datetime,
    window_end_utc: datetime,
    min_duration_minutes: int = 30,
) -> list[tuple[datetime, datetime]]:
    if not participants:
        return []
    if min_duration_minutes <= 0:
        raise ValueError("min_duration_minutes must be > 0")
    win_s = window_start_utc.astimezone(timezone.utc)
    win_e = window_end_utc.astimezone(timezone.utc)
    if win_s >= win_e:
        return []

    common = _participant_free_utc(participants[0], win_s, win_e)
    for p in participants[1:]:
        common = intersect_intervals(common, _participant_free_utc(p, win_s, win_e))
        if not common:
            return []

    min_delta = timedelta(minutes=min_duration_minutes)
    return [(s, e) for s, e in common if (e - s) >= min_delta]
