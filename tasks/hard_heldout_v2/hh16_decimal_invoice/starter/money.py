"""Money quantization and allocation helpers (starter stub)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal, ROUND_HALF_EVEN

CURRENCY_MINOR_UNITS: dict[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "JPY": 0,
    "BHD": 3,
    "KWD": 3,
}


def to_decimal(value: Decimal | int | str) -> Decimal:
    # BUG: accepts float instead of raising TypeError
    return Decimal(str(value))


def quantize_money(amount: Decimal, currency: str, *, rounding: str = ROUND_HALF_EVEN) -> Decimal:
    raise NotImplementedError("quantize_money not implemented")


def allocate_largest_remainder(
    total: Decimal,
    weights: Sequence[Decimal],
    currency: str,
) -> list[Decimal]:
    raise NotImplementedError("allocate_largest_remainder not implemented")
