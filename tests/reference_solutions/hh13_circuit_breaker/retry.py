"""Exponential backoff retry policy integrated with CircuitBreaker."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from breaker import CircuitBreaker, CircuitOpenError

T = TypeVar("T")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.1
    max_delay: float = 2.0
    backoff_factor: float = 2.0
    retry_on: tuple[type[BaseException], ...] = (RuntimeError,)
    jitter_fn: Callable[[float], float] | None = None

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.base_delay < 0 or self.max_delay < 0:
            raise ValueError("delays must be >= 0")
        if self.backoff_factor < 1.0:
            raise ValueError("backoff_factor must be >= 1.0")


def execute_with_retry(
    fn: Callable[[], T],
    policy: RetryPolicy,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
    breaker: CircuitBreaker | None = None,
) -> T:
    for attempt in range(1, policy.max_attempts + 1):
        try:
            return breaker.call(fn) if breaker is not None else fn()
        except CircuitOpenError:
            raise
        except BaseException as exc:
            if not isinstance(exc, policy.retry_on) or attempt >= policy.max_attempts:
                raise
            delay = min(
                policy.max_delay,
                policy.base_delay * (policy.backoff_factor ** (attempt - 1)),
            )
            if policy.jitter_fn is not None:
                delay = max(0.0, float(policy.jitter_fn(delay)))
            sleep_fn(delay)
    raise AssertionError("unreachable")
