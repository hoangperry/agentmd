"""Token-bucket, sliding-window log, and carryover period quota limiters."""

from __future__ import annotations

from collections import deque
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
        if capacity <= 0:
            raise ValueError("capacity must be > 0")
        if refill_rate <= 0:
            raise ValueError("refill_rate must be > 0")
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)
        self._clock = clock
        self._tokens = self.capacity
        self._last_refill = float(clock())

    def _refill(self) -> None:
        now = float(self._clock())
        dt = max(0.0, now - self._last_refill)
        if dt > 0.0:
            self._tokens = min(self.capacity, self._tokens + dt * self.refill_rate)
            self._last_refill = now

    def peek(self) -> float:
        self._refill()
        return self._tokens

    def can_acquire(self, cost: float = 1.0) -> tuple[bool, float, float]:
        c = float(cost)
        if c <= 0 or c > self.capacity:
            raise ValueError(f"cost must be in (0, {self.capacity}], got {c}")
        self._refill()
        if self._tokens + 1e-12 >= c:
            rem = max(0.0, self._tokens - c)
            return True, rem, 0.0
        retry = max(0.0, (c - self._tokens) / self.refill_rate)
        return False, self._tokens, retry

    def consume(self, cost: float) -> float:
        self._refill()
        self._tokens = max(0.0, self._tokens - float(cost))
        return self._tokens

    def try_acquire(self, cost: float = 1.0) -> Decision:
        ok, rem, retry = self.can_acquire(cost)
        if not ok:
            return Decision(allowed=False, remaining=rem, retry_after=retry)
        left = self.consume(cost)
        return Decision(allowed=True, remaining=left, retry_after=0.0)


class SlidingWindowLog:
    def __init__(self, limit: int, window_seconds: float, *, clock: Callable[[], float]) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.limit = int(limit)
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._events: deque[tuple[float, int]] = deque()
        self._used = 0

    def _prune(self) -> float:
        now = float(self._clock())
        cutoff = now - self.window_seconds
        while self._events and self._events[0][0] <= cutoff + 1e-12:
            _, c = self._events.popleft()
            self._used -= c
        return now

    def peek(self) -> float:
        self._prune()
        return float(self.limit - self._used)

    def can_acquire(self, cost: int = 1) -> tuple[bool, float, float]:
        c = int(cost)
        if c < 1 or c > self.limit:
            raise ValueError(f"cost must be in [1, {self.limit}], got {c}")
        now = self._prune()
        if self._used + c <= self.limit:
            return True, float(self.limit - self._used - c), 0.0
        needed = (self._used + c) - self.limit
        freed = 0
        release_ts = now
        for ts, ev_cost in self._events:
            freed += ev_cost
            release_ts = ts
            if freed >= needed:
                break
        retry = max(0.0, (release_ts + self.window_seconds) - now)
        return False, float(self.limit - self._used), retry

    def consume(self, cost: int) -> float:
        now = self._prune()
        c = int(cost)
        self._events.append((now, c))
        self._used += c
        return float(self.limit - self._used)

    def try_acquire(self, cost: int = 1) -> Decision:
        ok, rem, retry = self.can_acquire(cost)
        if not ok:
            return Decision(allowed=False, remaining=rem, retry_after=retry)
        left = self.consume(cost)
        return Decision(allowed=True, remaining=left, retry_after=0.0)


class CarryoverPeriodQuota:
    def __init__(
        self,
        limit: int,
        period_seconds: float,
        *,
        max_carryover: int = 0,
        clock: Callable[[], float],
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if period_seconds <= 0:
            raise ValueError("period_seconds must be > 0")
        if max_carryover < 0:
            raise ValueError("max_carryover must be >= 0")
        self.limit = int(limit)
        self.period_seconds = float(period_seconds)
        self.max_carryover = int(max_carryover)
        self._clock = clock
        now = float(clock())
        self._period_idx = int(now // self.period_seconds)
        self._available = self.limit

    def _rollover(self) -> float:
        now = float(self._clock())
        cur_idx = int(now // self.period_seconds)
        if cur_idx > self._period_idx:
            elapsed_periods = cur_idx - self._period_idx
            carry = min(
                self.max_carryover,
                self._available + (elapsed_periods - 1) * self.limit,
            )
            self._available = self.limit + carry
            self._period_idx = cur_idx
        return now

    def peek(self) -> float:
        self._rollover()
        return float(self._available)

    def can_acquire(self, cost: int = 1) -> tuple[bool, float, float]:
        c = int(cost)
        max_cap = self.limit + self.max_carryover
        if c < 1 or c > max_cap:
            raise ValueError(f"cost must be in [1, {max_cap}], got {c}")
        now = self._rollover()
        if self._available >= c:
            return True, float(self._available - c), 0.0
        next_period_start = (self._period_idx + 1) * self.period_seconds
        retry = max(0.0, next_period_start - now)
        return False, float(self._available), retry

    def consume(self, cost: int) -> float:
        self._rollover()
        self._available = max(0, self._available - int(cost))
        return float(self._available)

    def try_acquire(self, cost: int = 1) -> Decision:
        ok, rem, retry = self.can_acquire(cost)
        if not ok:
            return Decision(allowed=False, remaining=rem, retry_after=retry)
        left = self.consume(cost)
        return Decision(allowed=True, remaining=left, retry_after=0.0)
