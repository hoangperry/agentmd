"""Basic smoke test for hh07_calendar_tz."""

from __future__ import annotations

import unittest
from datetime import datetime

from tzdb import resolve_local_time


class TestSmoke(unittest.TestCase):
    def test_normal_local_time(self) -> None:
        dt = resolve_local_time(datetime(2026, 6, 15, 10, 0), "UTC")
        self.assertEqual(dt.hour, 10)


if __name__ == "__main__":
    unittest.main()
