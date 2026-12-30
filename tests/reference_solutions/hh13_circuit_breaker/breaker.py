"""Thread-safe Closed/Open/Half-Open circuit breaker with sliding-window failure tracking."""

from __future__ import annotations

import threading
import time
from collections import deque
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
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if recovery_timeout <= 0:
            raise ValueError("recovery_timeout must be > 0")
        if half_open_max_calls < 1:
            raise ValueError("half_open_max_calls must be >= 1")
        if success_threshold < 1:
            raise ValueError("success_threshold must be >= 1")
        if window_seconds is not None and window_seconds <= 0:
            raise ValueError("window_seconds must be > 0 when provided")

        self.failure_threshold = failure_threshold
        self.recovery_timeout = float(recovery_timeout)
        self.half_open_max_calls = half_open_max_calls
        self.success_threshold = success_threshold
        self.window_seconds = float(window_seconds) if window_seconds is not None else None
        self._clock = clock

        self._lock = threading.RLock()
        self._state = CircuitState.CLOSED
        self._opened_at: float | None = None
        self._failures: deque[float] = deque()
        self._half_open_in_flight = 0
        self._half_open_successes = 0
        self._total_calls = 0
        self._rejected_calls = 0

    def _prune_failures_locked(self, now: float) -> None:
        if self.window_seconds is None:
            return
        cutoff = now - self.window_seconds
        while self._failures and self._failures[0] < cutoff:
            self._failures.popleft()

    def _refresh_state_locked(self) -> CircuitState:
        now = self._clock()
        if (
            self._state == CircuitState.OPEN
            and self._opened_at is not None
            and (now - self._opened_at) >= self.recovery_timeout
        ):
            self._state = CircuitState.HALF_OPEN
            self._half_open_in_flight = 0
            self._half_open_successes = 0
        return self._state

    @property
    def state(self) -> CircuitState:
        with self._lock:
            return self._refresh_state_locked()

    def call(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        entered_half_open = False
        with self._lock:
            st = self._refresh_state_locked()
            if st == CircuitState.OPEN:
                self._rejected_calls += 1
                raise CircuitOpenError("Circuit breaker is OPEN")
            if st == CircuitState.HALF_OPEN:
                if self._half_open_in_flight >= self.half_open_max_calls:
                    self._rejected_calls += 1
                    raise CircuitOpenError("Circuit breaker HALF_OPEN probe limit reached")
                self._half_open_in_flight += 1
                entered_half_open = True
            self._total_calls += 1

        try:
            result = fn(*args, **kwargs)
        except Exception:
            with self._lock:
                if entered_half_open:
                    self._half_open_in_flight = max(0, self._half_open_in_flight - 1)
                self._on_failure_locked(entered_half_open)
            raise
        else:
            with self._lock:
                if entered_half_open:
                    self._half_open_in_flight = max(0, self._half_open_in_flight - 1)
                self._on_success_locked(entered_half_open)
            return result

    def _on_success_locked(self, was_half_open: bool) -> None:
        now = self._clock()
        if was_half_open or self._state == CircuitState.HALF_OPEN:
            if self._state == CircuitState.HALF_OPEN:
                self._half_open_successes += 1
                if self._half_open_successes >= self.success_threshold:
                    self._state = CircuitState.CLOSED
                    self._opened_at = None
                    self._half_open_successes = 0
                    self._failures.clear()
        elif self._state == CircuitState.CLOSED:
            if self.window_seconds is None:
                self._failures.clear()
            else:
                self._prune_failures_locked(now)

    def _on_failure_locked(self, was_half_open: bool) -> None:
        now = self._clock()
        if was_half_open or self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = now
            self._half_open_successes = 0
            self._failures.clear()
            self._failures.append(now)
            return
        if self._state == CircuitState.CLOSED:
            self._prune_failures_locked(now)
            self._failures.append(now)
            if len(self._failures) >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = now
                self._half_open_successes = 0

    def stats(self) -> dict[str, Any]:
        with self._lock:
            st = self._refresh_state_locked()
            self._prune_failures_locked(self._clock())
            return {
                "state": st.value,
                "failures_in_window": len(self._failures),
                "half_open_in_flight": self._half_open_in_flight,
                "half_open_successes": self._half_open_successes,
                "total_calls": self._total_calls,
                "rejected_calls": self._rejected_calls,
            }
