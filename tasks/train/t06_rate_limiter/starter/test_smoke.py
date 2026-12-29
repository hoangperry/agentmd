import unittest

from rate_limiter import RateLimiter


class TestRateLimiterSmoke(unittest.TestCase):
    def test_burst_and_refill(self) -> None:
        now = [100.0]
        rl = RateLimiter(rate_per_sec=2.0, capacity=2, clock=lambda: now[0])
        self.assertTrue(rl.allow("u1"))
        self.assertTrue(rl.allow("u1"))
        self.assertFalse(rl.allow("u1"))
        now[0] += 0.5
        self.assertTrue(rl.allow("u1"))


if __name__ == "__main__":
    unittest.main()
