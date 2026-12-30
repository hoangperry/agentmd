"""Buggy circuit breaker state machine (starter)."""

from __future__ import annotations

import time
from collections.abc import Callable
from enum import Enum
from typing import Any, TypeVar

T = TypeVar("T")


class CircuitOpenError(RuntimeError):
    """Raised when circuit breaker rejects a call."""


class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        recovery_timeout: float = 10.0,
        half_open_max_calls: int = 1,
        success_threshold: int = 2,
        window_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.half_open_max_calls = half_open_max_calls
        self.success_threshold = success_threshold
        self.window_seconds = window_seconds
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._opened_at: float | None = None
        self._failures: list[float] = []
        self._half_open_in_flight = 0
        self._half_open_successes = 0
        self._total_calls = 0
        self._rejected_calls = 0

    @property
    def state(self) -> CircuitState:
        # BUG: never transitions OPEN -> HALF_OPEN after recovery_timeout
        return self._state

    def call(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        if self._state == CircuitState.OPEN:
            self._rejected_calls += 1
            raise CircuitOpenError("Circuit is open")
        self._total_calls += 1
        try:
            res = fn(*args, **kwargs)
        except Exception:
            # BUG: never prunes window_seconds and doesn't handle HALF_OPEN
            self._failures.append(self._clock())
            if len(self._failures) >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
            raise
        self._failures.clear()
        return res

    def stats(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "failures_in_window": len(self._failures),
            "half_open_in_flight": self._half_open_in_flight,
            "half_open_successes": self._half_open_successes,
            "total_calls": self._total_calls,
            "rejected_calls": self._rejected_calls,
        }
