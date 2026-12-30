"""Cron expression parser (starter stub)."""

from __future__ import annotations

from dataclasses import dataclass


class CronSyntaxError(ValueError):
    """Raised when a cron expression has invalid syntax or ranges."""


@dataclass(frozen=True)
class CronSpec:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    dom_wildcard: bool
    dow_wildcard: bool


def parse_cron(expr: str) -> CronSpec:
    raise NotImplementedError("parse_cron not implemented")
