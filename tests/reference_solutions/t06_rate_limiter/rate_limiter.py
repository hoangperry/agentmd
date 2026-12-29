"""Reference solution for t06_rate_limiter."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable

_EPS = 1e-12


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
        if rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be > 0")
        if capacity < 1:
            raise ValueError("capacity must be >= 1")
        if max_keys < 1:
            raise ValueError("max_keys must be >= 1")
        if idle_ttl_sec <= 0:
            raise ValueError("idle_ttl_sec must be > 0")

        self.rate_per_sec = float(rate_per_sec)
        self.capacity = int(capacity)
        self.max_keys = int(max_keys)
        self.idle_ttl_sec = float(idle_ttl_sec)
        self.clock = clock
        self._lock = threading.Lock()
        # key -> (tokens, last_ts)
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def _prune_idle(self, now: float) -> None:
        expired = [
            k for k, (_, last_ts) in self._buckets.items() if (now - last_ts) > self.idle_ttl_sec
        ]
        for k in expired:
            del self._buckets[k]

    def _refill(self, tokens: float, last_ts: float, now: float) -> float:
        elapsed = max(0.0, now - last_ts)
        return min(float(self.capacity), tokens + elapsed * self.rate_per_sec)

    def allow(self, key: str, cost: float = 1.0) -> bool:
        if cost <= 0:
            raise ValueError("cost must be > 0")
        if cost > self.capacity:
            return False

        with self._lock:
            now = float(self.clock())
            self._prune_idle(now)

            if key in self._buckets:
                tokens, last_ts = self._buckets[key]
                tokens = self._refill(tokens, last_ts, now)
                self._buckets.move_to_end(key)
            else:
                while len(self._buckets) >= self.max_keys:
                    self._buckets.popitem(last=False)
                tokens = float(self.capacity)

            if tokens + _EPS >= cost:
                new_tokens = max(0.0, tokens - cost)
                self._buckets[key] = (new_tokens, now)
                return True

            self._buckets[key] = (tokens, now)
            return False

    def retry_after(self, key: str, cost: float = 1.0) -> float:
        if cost <= 0 or cost > self.capacity:
            raise ValueError("cost must be in (0, capacity]")

        with self._lock:
            now = float(self.clock())
            self._prune_idle(now)
            if key not in self._buckets:
                return 0.0
            tokens, last_ts = self._buckets[key]
            avail = self._refill(tokens, last_ts, now)
            if avail + _EPS >= cost:
                return 0.0
            return (cost - avail) / self.rate_per_sec

    def active_keys(self) -> int:
        with self._lock:
            now = float(self.clock())
            self._prune_idle(now)
            return len(self._buckets)
