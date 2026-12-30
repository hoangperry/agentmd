"""Rate limiters (starter stub)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    allowed: bool
    remaining: float
    retry_after: float
    denied_by: str | None = None


class TokenBucket:
    def __init__(self, capacity: float, refill_rate: float, *, clock: Callable[[], float]) -> None:
        raise NotImplementedError("TokenBucket not implemented")


class SlidingWindowLog:
    def __init__(self, limit: int, window_seconds: float, *, clock: Callable[[], float]) -> None:
        raise NotImplementedError("SlidingWindowLog not implemented")


class CarryoverPeriodQuota:
    def __init__(
        self,
        limit: int,
        period_seconds: float,
        *,
        max_carryover: int = 0,
        clock: Callable[[], float],
    ) -> None:
        raise NotImplementedError("CarryoverPeriodQuota not implemented")
