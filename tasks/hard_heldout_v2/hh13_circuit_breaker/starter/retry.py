"""Buggy retry policy executor (starter)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from breaker import CircuitBreaker

T = TypeVar("T")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.1
    max_delay: float = 2.0
    backoff_factor: float = 2.0
    retry_on: tuple[type[BaseException], ...] = (RuntimeError,)
    jitter_fn: Callable[[float], float] | None = None


def execute_with_retry(
    fn: Callable[[], T],
    policy: RetryPolicy,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
    breaker: CircuitBreaker | None = None,
) -> T:
    # BUG: retries CircuitOpenError, ignores max_delay cap, sleeps after final attempt
    last_exc: BaseException | None = None
    for attempt in range(1, policy.max_attempts + 1):
        try:
            return breaker.call(fn) if breaker is not None else fn()
        except Exception as exc:
            last_exc = exc
            delay = policy.base_delay * (policy.backoff_factor ** (attempt - 1))
            sleep_fn(delay)
    assert last_exc is not None
    raise last_exc
