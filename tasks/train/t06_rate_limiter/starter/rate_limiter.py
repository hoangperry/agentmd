"""Starter implementation for t06_rate_limiter (incomplete/buggy)."""

from __future__ import annotations

import time
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self,
        rate_per_sec: float,
        capacity: int,
        *,
        max_keys: int = 1000,
        idle_ttl_sec: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.rate_per_sec = rate_per_sec
        self.capacity = capacity
        self.max_keys = max_keys
        self.idle_ttl_sec = idle_ttl_sec
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str, cost: float = 1.0) -> bool:
        now = self.clock()
        tokens, last = self._buckets.get(key, (float(self.capacity), now))
        tokens = min(float(self.capacity), tokens + (now - last) * self.rate_per_sec)
        if tokens >= cost:
            self._buckets[key] = (tokens - cost, now)
            return True
        self._buckets[key] = (tokens, now)
        return False

    def retry_after(self, key: str, cost: float = 1.0) -> float:
        return 0.0

    def active_keys(self) -> int:
        return len(self._buckets)
