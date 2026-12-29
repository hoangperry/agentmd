import unittest

from rrule_expander import expand_rrule


class TestRruleSmoke(unittest.TestCase):
    def test_daily_count(self) -> None:
        self.assertEqual(
            expand_rrule("FREQ=DAILY;COUNT=3", "2026-01-01"),
            ["2026-01-01", "2026-01-02", "2026-01-03"],
        )


if __name__ == "__main__":
    unittest.main()
