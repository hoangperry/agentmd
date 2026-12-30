"""Deterministic monotonic clock (starter stub)."""

from __future__ import annotations


class MonotonicClock:
    def __init__(self, start: float = 0.0) -> None:
        self._now = float(start)

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        if seconds < 0:
            raise ValueError("seconds must be >= 0")
        self._now += float(seconds)
        return self._now
