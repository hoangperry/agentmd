"""Basic smoke test for ht07_accounting_ledger."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal

from accounts import Account, ChartOfAccounts
from posting import Ledger, PostingLine


class TestSmoke(unittest.TestCase):
    def test_balanced_post(self) -> None:
        chart = ChartOfAccounts()
        chart.add_account(Account("1000", "Cash", "ASSET", "USD"))
        chart.add_account(Account("4000", "Revenue", "REVENUE", "USD"))
        ledger = Ledger(chart)
        je = ledger.post(
            "JE-1",
            date(2026, 1, 1),
            "Sale",
            [
                PostingLine("1000", "DEBIT", Decimal("10.00"), "USD"),
                PostingLine("4000", "CREDIT", Decimal("10.00"), "USD"),
            ],
        )
        self.assertEqual(je.entry_id, "JE-1")


if __name__ == "__main__":
    unittest.main()
