"""Starter implementation for h08_cache_lru_ttl (buggy)."""

from __future__ import annotations

import time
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
        self.capacity = capacity
        self.default_ttl = default_ttl
        self.clock = clock
        self._data: dict[Any, tuple[Any, float | None]] = {}
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: Any, default: Any = None) -> Any:
        entry = self._data.get(key)
        if entry is None:
            self._misses += 1
            return default
        val, exp = entry
        if exp is not None and self.clock() > exp:
            self._misses += 1
            return default
        if val is None:
            self._misses += 1
            return default
        self._hits += 1
        return val

    def set(self, key: Any, value: Any, ttl: float | None = None) -> None:
        if len(self._data) >= self.capacity and key not in self._data:
            oldest = next(iter(self._data))
            del self._data[oldest]
            self._evictions += 1
        eff = ttl if ttl is not None else self.default_ttl
        exp = (self.clock() + eff) if eff is not None else None
        self._data[key] = (value, exp)

    def delete(self, key: Any) -> bool:
        return self._data.pop(key, None) is not None

    def size(self) -> int:
        return len(self._data)

    def stats(self) -> dict[str, int]:
        return {"hits": self._hits, "misses": self._misses, "evictions": self._evictions}

    def clear(self) -> None:
        self._data.clear()
