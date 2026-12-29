import unittest

from cron_next import next_run


class TestCronSmoke(unittest.TestCase):
    def test_every_15_minutes(self) -> None:
        self.assertEqual(
            next_run("*/15 * * * *", "2026-01-01T10:02:00Z"),
            "2026-01-01T10:15:00Z",
        )

    def test_fixed_daily(self) -> None:
        self.assertEqual(
            next_run("30 8 * * *", "2026-01-01T08:30:00Z"),
            "2026-01-02T08:30:00Z",
        )


if __name__ == "__main__":
    unittest.main()
