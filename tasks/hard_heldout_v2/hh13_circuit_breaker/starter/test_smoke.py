"""Smoke tests for hh13_circuit_breaker."""

from __future__ import annotations

import unittest

from breaker import CircuitBreaker, CircuitState
from bulkhead import Bulkhead
from clock import FakeClock
from retry import RetryPolicy, execute_with_retry


class TestResilienceSmoke(unittest.TestCase):
    def test_basic_happy_path(self) -> None:
        clk = FakeClock(10.0)
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=5.0, clock=clk.now)
        bh = Bulkhead(max_concurrent=2, max_queue=1)
        out = execute_with_retry(
            lambda: bh.submit(lambda: 42),
            RetryPolicy(max_attempts=2),
            sleep_fn=clk.sleep,
            breaker=cb,
        )
        self.assertEqual(out, 42)
        self.assertEqual(cb.state, CircuitState.CLOSED)


if __name__ == "__main__":
    unittest.main()
