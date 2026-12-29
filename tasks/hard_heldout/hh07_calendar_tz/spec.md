# Task: `hh07_calendar_tz` — Timezone-Aware Recurrence & Meeting Overlap Finder

Implement a 3-file timezone-aware recurrence and multi-participant meeting planner (`tzdb.py`, `recurrence.py`, `planner.py`) using Python 3.11+ standard library only (`zoneinfo.ZoneInfo`, `datetime`, etc.; NO `eval()` or `exec()`).

## Required Module APIs

### 1. `tzdb.py`
- `class NonexistentTimeError(ValueError): pass`
- `class AmbiguousTimeError(ValueError): pass`
- `get_zone(tz_name: str) -> ZoneInfo`: validate IANA timezone name (raise `ValueError` if invalid).
- `classify_local_time(naive_dt: datetime, tz_name: str) -> str`:
  - Require `naive_dt.tzinfo is None` (else `ValueError`).
  - Return `"nonexistent"` if `naive_dt` falls inside a spring-forward DST gap, `"ambiguous"` if `naive_dt` falls inside a fall-back DST overlap (two distinct UTC offsets for `fold=0` vs `fold=1`), or `"normal"` otherwise.
- `resolve_local_time(naive_dt: datetime, tz_name: str, *, nonexistent: str = "shift_forward", ambiguous: str = "first") -> datetime`:
  - `nonexistent`: `"shift_forward"` (resolve to the post-gap local time obtained by round-tripping `fold=0` through UTC) or `"raise"` (`NonexistentTimeError`).
  - `ambiguous`: `"first"` (`fold=0`, earlier UTC instant), `"second"` (`fold=1`, later UTC instant), or `"raise"` (`AmbiguousTimeError`).
  - Returns timezone-aware `datetime` in `ZoneInfo(tz_name)`.

### 2. `recurrence.py`
- `@dataclass(frozen=True) class RecurringEvent`:
  - `start_local: datetime` (naive wall-clock start time in `tz_name`)
  - `duration_minutes: int` (must be `> 0`)
  - `tz_name: str`
  - `freq: str` (`"DAILY"` or `"WEEKLY"`)
  - `interval: int = 1` (`>= 1`)
  - `byweekday: tuple[int, ...] = ()` (`0=Mon..6=Sun`, optional for `"WEEKLY"`)
  - `count: int | None = None` (counts non-excluded generated occurrences)
  - `until_utc: datetime | None = None` (inclusive UTC upper bound on occurrence start)
  - `exdates_local: tuple[date | datetime, ...] = ()` (excluded local dates or exact naive local start datetimes)
- `expand_occurrences(event: RecurringEvent, *, window_start_utc: datetime, window_end_utc: datetime, nonexistent: str = "shift_forward", ambiguous: str = "first") -> list[tuple[datetime, datetime]]`:
  - Preserves local wall-clock time across DST transitions in `event.tz_name`.
  - Applies `exdates_local` exclusions (matching either `occ_local.date()` for `date` entries or exact `occ_local` for `datetime` entries).
  - Handles spring-forward nonexistent wall times via `nonexistent` (`"shift_forward"`, `"skip"`, or `"raise"`) and fall-back ambiguous wall times via `ambiguous` (`"first"`, `"second"`, or `"raise"`).
  - Converts each `(start, start + timedelta(minutes=duration_minutes))` to `timezone.utc` and returns sorted UTC `(start_utc, end_utc)` tuples overlapping `[window_start_utc, window_end_utc)` (i.e. `end_utc > window_start_utc and start_utc < window_end_utc`).

### 3. `planner.py`
- `@dataclass(frozen=True) class ParticipantSchedule`:
  - `name: str`
  - `tz_name: str`
  - `work_start_hour: int = 9` (0..23)
  - `work_end_hour: int = 17` (1..24, `> work_start_hour`)
  - `work_days: tuple[int, ...] = (0, 1, 2, 3, 4)` (`0=Mon..6=Sun`)
  - `busy_utc: tuple[tuple[datetime, datetime], ...] = ()`
  - `recurring_busy: tuple[RecurringEvent, ...] = ()`
- `subtract_intervals(base: Sequence[tuple[datetime, datetime]], busy: Sequence[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]`:
  - Normalize/merge intervals and subtract all `busy` intervals from `base`, returning sorted disjoint non-empty intervals.
- `intersect_intervals(a: Sequence[tuple[datetime, datetime]], b: Sequence[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]`:
  - Return sorted disjoint non-empty intersection of two interval sets.
- `find_common_free_slots(participants: Sequence[ParticipantSchedule], *, window_start_utc: datetime, window_end_utc: datetime, min_duration_minutes: int = 30) -> list[tuple[datetime, datetime]]`:
  - Compute each participant's working-hour UTC availability across `[window_start_utc, window_end_utc)` in their local IANA timezone, subtract both `busy_utc` and expanded `recurring_busy` occurrences, intersect across all participants, and return sorted UTC `(start_utc, end_utc)` slots with length `>= min_duration_minutes`!

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
