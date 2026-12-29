"""Reference solution for h08_cache_lru_ttl."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any


class LRUTTLCache:
    def __init__(
        self,
        capacity: int,
        default_ttl: float | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if capacity < 0:
            raise ValueError("capacity must be >= 0")
        if default_ttl is not None and default_ttl <= 0:
            raise ValueError("default_ttl must be > 0")

        self.capacity = int(capacity)
        self.default_ttl = float(default_ttl) if default_ttl is not None else None
        self.clock = clock
        self._lock = threading.Lock()
        self._data: OrderedDict[Any, tuple[Any, float | None]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def _purge_expired(self, now: float) -> None:
        expired_keys = [
            k for k, (_, exp) in self._data.items() if exp is not None and now >= exp
        ]
        for k in expired_keys:
            del self._data[k]

    def get(self, key: Any, default: Any = None) -> Any:
        with self._lock:
            if key not in self._data:
                self._misses += 1
                return default
            val, exp = self._data[key]
            now = float(self.clock())
            if exp is not None and now >= exp:
                del self._data[key]
                self._misses += 1
                return default
            self._data.move_to_end(key)
            self._hits += 1
            return val

    def set(self, key: Any, value: Any, ttl: float | None = None) -> None:
        if ttl is not None and ttl <= 0:
            raise ValueError("ttl must be > 0")

        with self._lock:
            if self.capacity == 0:
                return
            now = float(self.clock())
            self._purge_expired(now)

            eff_ttl = float(ttl) if ttl is not None else self.default_ttl
            expires_at = (now + eff_ttl) if eff_ttl is not None else None

            if key in self._data:
                self._data[key] = (value, expires_at)
                self._data.move_to_end(key)
                return

            while len(self._data) >= self.capacity:
                self._data.popitem(last=False)
                self._evictions += 1

            self._data[key] = (value, expires_at)

    def delete(self, key: Any) -> bool:
        with self._lock:
            if key not in self._data:
                return False
            _, exp = self._data.pop(key)
            now = float(self.clock())
            if exp is not None and now >= exp:
                return False
            return True

    def size(self) -> int:
        with self._lock:
            self._purge_expired(float(self.clock()))
            return len(self._data)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
            }

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
