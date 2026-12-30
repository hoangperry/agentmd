"""Thread-safe bulkhead concurrency & bounded wait-queue limiter."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


class BulkheadRejectedError(RuntimeError):
    """Raised when bulkhead active + queued capacity is full."""


class Bulkhead:
    def __init__(self, max_concurrent: int, max_queue: int = 0) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        if max_queue < 0:
            raise ValueError("max_queue must be >= 0")
        self.max_concurrent = max_concurrent
        self.max_queue = max_queue
        self._cond = threading.Condition()
        self._active = 0
        self._queued = 0
        self._completed = 0
        self._failed = 0
        self._rejected = 0
        self._peak_active = 0

    def submit(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        with self._cond:
            if self._active < self.max_concurrent:
                self._active += 1
            elif self._queued < self.max_queue:
                self._queued += 1
                try:
                    while self._active >= self.max_concurrent:
                        self._cond.wait()
                    self._active += 1
                finally:
                    self._queued -= 1
            else:
                self._rejected += 1
                raise BulkheadRejectedError("Bulkhead concurrency and queue capacity exhausted")

            if self._active > self._peak_active:
                self._peak_active = self._active

        try:
            result = fn(*args, **kwargs)
        except BaseException:
            with self._cond:
                self._failed += 1
                self._active -= 1
                self._cond.notify()
            raise
        else:
            with self._cond:
                self._completed += 1
                self._active -= 1
                self._cond.notify()
            return result

    def stats(self) -> dict[str, int]:
        with self._cond:
            return {
                "active": self._active,
                "queued": self._queued,
                "completed": self._completed,
                "failed": self._failed,
                "rejected": self._rejected,
                "peak_active": self._peak_active,
            }
