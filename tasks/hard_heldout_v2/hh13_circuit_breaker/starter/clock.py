"""Deterministic injectable clock (buggy starter)."""

from __future__ import annotations


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self._now = float(start)
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        self._now += seconds
        return self._now

    def sleep(self, seconds: float) -> None:
        # BUG: records sleep but forgets to advance clock
        self.sleeps.append(seconds)
