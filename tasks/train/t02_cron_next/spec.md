# Task: `t02_cron_next` — 5-Field Cron Next-Run Calculator

Implement a deterministic 5-field cron next-run calculator in `cron_next.py` using Python 3.11+ standard library only.

## Required Public API (`cron_next.py`)

`next_run(expr: str, after_iso: str) -> str`

- `expr`: standard 5-field cron expression separated by whitespace:
  `minute hour day_of_month month day_of_week`
  - `minute`: `0`–`59`
  - `hour`: `0`–`23`
  - `day_of_month` (DOM): `1`–`31`
  - `month`: `1`–`12`
  - `day_of_week` (DOW): `0`–`7` where both `0` and `7` represent Sunday (`1`=Monday .. `6`=Saturday).
- Supported field syntax (combinable with `,` lists):
  - `*`
  - `*/step`
  - `value`
  - `start-end`
  - `start-end/step`
- `after_iso`: UTC ISO-8601 timestamp string (`YYYY-MM-DDTHH:MM:SSZ` or `YYYY-MM-DDTHH:MMZ` or with `+00:00`).
- Returns the **strictly next** matching UTC timestamp (`> after_iso` at minute granularity: if `after_iso` is `12:00:00Z` or `12:00:30Z`, the earliest possible match is `12:01:00Z`), formatted as `YYYY-MM-DDTHH:MM:00Z`.
- **DOM / DOW Semantics (Vixie Cron Standard):**
  - If BOTH `day_of_month` and `day_of_week` are restricted (i.e., neither field is `"*"` or starts with `"*/"`? Specifically: neither field is unrestricted `"*"` — note `"*/n"` IS restricted, only literal `"*"` is unrestricted): a date matches if EITHER DOM matches **OR** DOW matches!
  - If either `day_of_month == "*"` or `day_of_week == "*"` (or both): a date matches only when BOTH fields match (AND semantics).
- **Leap Years & Multi-Year Lookahead:**
  - Must correctly handle leap-year Feb 29 (e.g., `0 0 29 2 *` after `2025-03-01T00:00:00Z` -> `2028-02-29T00:00:00Z`, and skip non-leap century year `2100` -> `2104-02-29T00:00:00Z`).
- **Validation (`ValueError`):**
  - Must raise `ValueError` for:
    - Wrong number of fields (`!= 5`).
    - Out-of-range values, non-numeric tokens, empty list items, `step <= 0`, inverted ranges (`start > end`).
    - Invalid `after_iso`.
    - Impossible calendar schedule (e.g., `0 0 31 2 *` or `0 0 31 4 *` when DOW is `*`).

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Must execute fast (jump by month/day/hour rather than stepping years minute-by-minute).
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
