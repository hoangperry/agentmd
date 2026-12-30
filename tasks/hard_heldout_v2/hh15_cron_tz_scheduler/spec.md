# Task: `hh15_cron_tz_scheduler` — Strict 5-Field Cron + IANA Timezone Scheduler

Implement a 2-file strict 5-field POSIX cron parser and IANA `zoneinfo` DST-aware next-N scheduler (`parser.py`, `scheduler.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `parser.py`
- `class CronSyntaxError(ValueError): pass`
- `@dataclass(frozen=True) class CronSpec`:
  - `minutes: frozenset[int]` (`0..59`)
  - `hours: frozenset[int]` (`0..23`)
  - `days: frozenset[int]` (`1..31`)
  - `months: frozenset[int]` (`1..12`)
  - `weekdays: frozenset[int]` (`0..6`, where `0 = Sunday, 1 = Monday, ..., 6 = Saturday`)
  - `dom_wildcard: bool` (`True` iff the raw DOM field string is exactly `"*"`)
  - `dow_wildcard: bool` (`True` iff the raw DOW field string is exactly `"*"`)
- `parse_cron(expr: str) -> CronSpec`:
  - Parses exactly 5 whitespace-separated fields: `minute hour dom month dow`.
  - Raises `CronSyntaxError` on wrong field count, empty string, invalid tokens, out-of-range numbers, inverted ranges (`start > end`), or non-positive steps (`step <= 0`).
  - Supports `*`, `*/step`, `N`, `A-B`, `A-B/step`, and comma-separated lists of these.
  - Month field supports case-insensitive 3-letter aliases `JAN`..`DEC` (`1`..`12`).
  - DOW field supports `0..7` (BOTH `0` and `7` normalize to `0` = Sunday!) and case-insensitive 3-letter aliases `SUN`..`SAT` (`0`..`6`).

### 2. `scheduler.py`
- `next_runs(expr: str, start: datetime, count: int, *, tz_name: str = "UTC", gap_policy: str = "skip") -> list[datetime]`:
  - Validates:
    - `start` MUST be timezone-aware (`start.tzinfo is not None`), else raise `ValueError`.
    - `count >= 0`, else raise `ValueError` (`count == 0` returns `[]`).
    - `gap_policy in {"skip", "shift_forward"}`, else raise `ValueError`.
    - `tz_name` must be a valid IANA zone (`ZoneInfo(tz_name)`), else raise `ValueError`.
  - Converts `start` to `tz = ZoneInfo(tz_name)` and returns the next `count` timezone-aware firing `datetime` objects in `tz` whose UTC instant is **strictly greater** than `start`'s UTC instant (`dt.timestamp() > start.timestamp()`).
  - **POSIX DOM / DOW matching rule**:
    - If BOTH `dom_wildcard` is `False` AND `dow_wildcard` is `False`: a calendar date matches if `(day in spec.days) OR (cron_dow in spec.weekdays)` (where Python `weekday()`: Mon=0..Sun=6 converts to `cron_dow = (dt.weekday() + 1) % 7`).
    - Otherwise (at least one is `*`): a calendar date matches if `(day in spec.days) AND (cron_dow in spec.weekdays)`.
  - **DST Spring-Forward Nonexistent Gap** (e.g., `America/New_York` 2024-03-10 `02:00..02:59` does not exist; clocks jump `01:59 EST -> 03:00 EDT`):
    - `gap_policy == "skip"`: nonexistent local times are skipped and do NOT fire.
    - `gap_policy == "shift_forward"`: a nonexistent local time shifts forward to the exact first valid instant after the gap (e.g. `2024-03-10 03:00:00-04:00`), deduplicating if multiple cron times collapse onto the same shifted instant (and only emitting if strictly after `start`).
  - **DST Fall-Back Ambiguous Fold** (e.g., `America/New_York` 2024-11-03 `01:00..01:59` occurs twice: `fold=0` EDT and `fold=1` EST):
    - Each scheduled wall-clock time fires **EXACTLY ONCE** on `fold=0` (first occurrence, pre-transition offset) and MUST NOT double-fire on `fold=1`!
    - If `start` is already at or after `fold=0` of a scheduled time, that time does NOT fire again on `fold=1`.
  - **Leap-year & month-end boundaries**: e.g. `0 0 29 2 *` advances across non-leap years efficiently without slow minute-by-minute brute force.
  - Output `datetime` objects MUST be strictly ascending in UTC instant.

## Constraints
- Python 3.11+ standard library only (`zoneinfo`, `datetime`); NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
