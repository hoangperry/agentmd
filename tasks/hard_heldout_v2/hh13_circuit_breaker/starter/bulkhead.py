"""Buggy bulkhead concurrency limiter (starter)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


class BulkheadRejectedError(RuntimeError):
    """Raised when bulkhead concurrency + queue capacity is exhausted."""


class Bulkhead:
    def __init__(self, max_concurrent: int, max_queue: int = 0) -> None:
        self.max_concurrent = max_concurrent
        self.max_queue = max_queue
        self._active = 0
        self._queued = 0
        self._completed = 0
        self._failed = 0
        self._rejected = 0
        self._peak_active = 0

    def submit(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        # BUG: not thread-safe, leaks _active on exception, no queueing
        if self._active >= self.max_concurrent:
            self._rejected += 1
            raise BulkheadRejectedError("Bulkhead full")
        self._active += 1
        self._peak_active = max(self._peak_active, self._active)
        res = fn(*args, **kwargs)
        self._completed += 1
        self._active -= 1
        return res

    def stats(self) -> dict[str, int]:
        return {
            "active": self._active,
            "queued": self._queued,
            "completed": self._completed,
            "failed": self._failed,
            "rejected": self._rejected,
            "peak_active": self._peak_active,
        }
