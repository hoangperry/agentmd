"""Smoke tests for hh16_decimal_invoice."""

from __future__ import annotations

import unittest
from decimal import Decimal

from invoice import LineItem, calculate_invoice


class TestDecimalInvoiceSmoke(unittest.TestCase):
    def test_basic_usd_invoice(self) -> None:
        inv = calculate_invoice(
            [LineItem("A", Decimal("2"), Decimal("10.00"), Decimal("0.10"))],
            currency="USD",
        )
        self.assertEqual(inv["subtotal"], Decimal("20.00"))
        self.assertEqual(inv["tax_total"], Decimal("2.00"))
        self.assertEqual(inv["grand_total"], Decimal("22.00"))


if __name__ == "__main__":
    unittest.main()
