"""Strict 5-field POSIX cron parser."""

from __future__ import annotations

from dataclasses import dataclass

_MONTH_ALIASES: dict[str, int] = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4,
    "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8,
    "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

_DOW_ALIASES: dict[str, int] = {
    "SUN": 0, "MON": 1, "TUE": 2, "WED": 3,
    "THU": 4, "FRI": 5, "SAT": 6,
}


class CronSyntaxError(ValueError):
    """Raised when a cron expression has invalid syntax or out-of-range values."""


@dataclass(frozen=True)
class CronSpec:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    dom_wildcard: bool
    dow_wildcard: bool


def _parse_atom(
    tok: str,
    lo: int,
    hi: int,
    aliases: dict[str, int] | None,
) -> int:
    up = tok.strip().upper()
    if not up:
        raise CronSyntaxError("Empty cron atom")
    if aliases and up in aliases:
        return aliases[up]
    if not up.isdigit():
        raise CronSyntaxError(f"Invalid cron token: {tok!r}")
    val = int(up)
    if val < lo or val > hi:
        raise CronSyntaxError(f"Cron value {val} out of range [{lo}, {hi}]")
    return val


def _parse_field(
    raw: str,
    lo: int,
    hi: int,
    *,
    aliases: dict[str, int] | None = None,
    normalize_sunday: bool = False,
) -> frozenset[int]:
    if not raw:
        raise CronSyntaxError("Empty cron field")
    values: set[int] = set()
    for part in raw.split(","):
        if not part:
            raise CronSyntaxError(f"Empty list item in cron field {raw!r}")
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2:
                raise CronSyntaxError(f"Invalid step syntax: {part!r}")
            base, step_str = pieces
            if not step_str.isdigit():
                raise CronSyntaxError(f"Invalid step value: {step_str!r}")
            step = int(step_str)
            if step <= 0:
                raise CronSyntaxError(f"Step must be > 0, got {step}")
        else:
            base = part
            step = 1

        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2:
                raise CronSyntaxError(f"Invalid range syntax: {base!r}")
            start = _parse_atom(bounds[0], lo, hi, aliases)
            end = _parse_atom(bounds[1], lo, hi, aliases)
            if start > end:
                raise CronSyntaxError(f"Inverted range {start}-{end} in {raw!r}")
        else:
            if "/" in part:
                raise CronSyntaxError(f"Step requires '*' or range in {part!r}")
            val = _parse_atom(base, lo, hi, aliases)
            start = end = val

        for v in range(start, end + 1, step):
            values.add(0 if (normalize_sunday and v == 7) else v)

    if not values:
        raise CronSyntaxError(f"Cron field produced empty set: {raw!r}")
    return frozenset(values)


def parse_cron(expr: str) -> CronSpec:
    if not isinstance(expr, str) or not expr.strip():
        raise CronSyntaxError("Cron expression must be a non-empty string")
    fields = expr.strip().split()
    if len(fields) != 5:
        raise CronSyntaxError(f"Expected 5 cron fields, got {len(fields)}: {expr!r}")

    f_min, f_hr, f_dom, f_mon, f_dow = fields
    minutes = _parse_field(f_min, 0, 59)
    hours = _parse_field(f_hr, 0, 23)
    days = _parse_field(f_dom, 1, 31)
    months = _parse_field(f_mon, 1, 12, aliases=_MONTH_ALIASES)
    weekdays = _parse_field(f_dow, 0, 7, aliases=_DOW_ALIASES, normalize_sunday=True)

    return CronSpec(
        minutes=minutes,
        hours=hours,
        days=days,
        months=months,
        weekdays=weekdays,
        dom_wildcard=(f_dom == "*"),
        dow_wildcard=(f_dow == "*"),
    )
