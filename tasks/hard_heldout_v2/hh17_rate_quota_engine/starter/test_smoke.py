"""Smoke tests for hh17_rate_quota_engine."""

from __future__ import annotations

import unittest

from clock import MonotonicClock
from quota import HierarchicalQuotaEngine, ScopePolicy


class TestQuotaSmoke(unittest.TestCase):
    def test_basic_allow_and_deny(self) -> None:
        clk = MonotonicClock(0.0)
        eng = HierarchicalQuotaEngine(
            clock=clk.now,
            default_user_policy=ScopePolicy(bucket=(2.0, 1.0)),
        )
        self.assertTrue(eng.check("t1", "u1").allowed)
        self.assertTrue(eng.check("t1", "u1").allowed)
        d3 = eng.check("t1", "u1")
        self.assertFalse(d3.allowed)
        self.assertAlmostEqual(d3.retry_after, 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
