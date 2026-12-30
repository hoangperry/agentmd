"""Multi-currency invoice and credit-note engine (starter stub)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any


@dataclass(frozen=True)
class LineItem:
    sku: str
    qty: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    discount_pct: Decimal = Decimal("0")


def calculate_invoice(
    items: Sequence[LineItem],
    *,
    currency: str,
    tax_mode: str = "exclusive",
    invoice_discount: Decimal = Decimal("0"),
    rounding: str = ROUND_HALF_EVEN,
) -> dict[str, Any]:
    raise NotImplementedError("calculate_invoice not implemented")


def issue_credit_note(
    invoice: dict[str, Any],
    *,
    refund_amount: Decimal | None = None,
    line_quantities: Mapping[str, Decimal] | None = None,
) -> dict[str, Any]:
    raise NotImplementedError("issue_credit_note not implemented")
