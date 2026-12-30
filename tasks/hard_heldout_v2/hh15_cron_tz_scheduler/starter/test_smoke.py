"""Smoke tests for hh15_cron_tz_scheduler."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from scheduler import next_runs


class TestCronTzSmoke(unittest.TestCase):
    def test_basic_utc_schedule(self) -> None:
        start = datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc)
        runs = next_runs("*/15 * * * *", start, 3, tz_name="UTC")
        self.assertEqual(len(runs), 3)
        self.assertEqual(runs[0], datetime(2025, 1, 1, 0, 15, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
