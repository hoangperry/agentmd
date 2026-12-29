# Task: `h01_rrule_expander` — iCalendar RRULE Date Expander

Implement a deterministic iCalendar RRULE subset expander in `rrule_expander.py` using Python 3.11+ standard library only.

## Required Public API (`rrule_expander.py`)

`expand_rrule(rrule: str, dtstart: str, *, max_occurrences: int = 1000) -> list[str]`

- `dtstart`: ISO date string `YYYY-MM-DD`.
- `rrule`: semicolon-separated `KEY=VALUE` string (optional leading `RRULE:` prefix allowed).
- Supported keys:
  - `FREQ` (required): `DAILY`, `WEEKLY`, `MONTHLY`, `YEARLY`.
  - `INTERVAL` (optional, default `1`): positive integer `>= 1`.
  - `COUNT` (optional): positive integer `>= 1`.
  - `UNTIL` (optional): inclusive end date `YYYY-MM-DD` or `YYYYMMDD`.
  - `BYDAY` (optional): comma-separated weekday codes from `MO,TU,WE,TH,FR,SA,SU`.
    - For `WEEKLY`: in each active week (stepping by `INTERVAL` weeks from `dtstart`'s Monday-based ISO week), emits all matching `BYDAY` dates in chronological order that are `>= dtstart` (and `<= UNTIL` if specified).
    - For `DAILY`: keeps only generated dates whose weekday is in `BYDAY`.
- **Month-End Clamping (`MONTHLY` and `YEARLY`):**
  - Preserve `dtstart.day` as the target anchor day and clamp to the last valid day of shorter months:
    - Example: `dtstart="2025-01-31"`, `FREQ=MONTHLY;COUNT=4` -> `["2025-01-31", "2025-02-28", "2025-03-31", "2025-04-30"]`.
    - Example: `dtstart="2024-02-29"`, `FREQ=YEARLY;COUNT=5` -> `["2024-02-29", "2025-02-28", "2026-02-28", "2027-02-28", "2028-02-29"]`.
- **Validation (`ValueError`):**
  - Raise `ValueError` if BOTH `COUNT` and `UNTIL` are specified (forbidden by RFC 5545).
  - Raise `ValueError` on missing/invalid `FREQ`, unknown RRULE key, `INTERVAL <= 0`, `COUNT <= 0`, invalid `BYDAY` code, or invalid `dtstart`/`UNTIL`.
  - If neither `COUNT` nor `UNTIL` is specified, cap output at `max_occurrences` items (raise `ValueError` if `max_occurrences < 1`).
  - If `UNTIL < dtstart`, return `[]`.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
