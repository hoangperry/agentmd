"""Reference implementation: historical effective-date FX snapshot table."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from accounts import quantize_money, to_exact_decimal, validate_currency


class FXRateNotFoundError(ValueError):
    """Raised when no FX rate exists on or before the requested as_of date."""


class FXTable:
    def __init__(self) -> None:
        self._rates: dict[tuple[str, str], dict[date, Decimal]] = {}

    def add_rate(
        self,
        base: str,
        quote: str,
        rate: Decimal | str | int,
        effective_date: date,
    ) -> None:
        b = validate_currency(base)
        q = validate_currency(quote)
        if b == q:
            raise ValueError("Base and quote currencies must differ")
        dec_rate = to_exact_decimal(rate)
        if dec_rate <= 0:
            raise ValueError(f"FX rate must be positive, got {dec_rate}")
        self._rates.setdefault((b, q), {})[effective_date] = dec_rate

    def _latest_on_or_before(self, base: str, quote: str, as_of: date) -> Decimal | None:
        dated = self._rates.get((base, quote))
        if not dated:
            return None
        eligible = [d for d in dated if d <= as_of]
        if not eligible:
            return None
        return dated[max(eligible)]

    def get_rate(self, base: str, quote: str, as_of: date) -> Decimal:
        b = validate_currency(base)
        q = validate_currency(quote)
        if b == q:
            return Decimal("1")
        direct = self._latest_on_or_before(b, q, as_of)
        if direct is not None:
            return direct
        inv = self._latest_on_or_before(q, b, as_of)
        if inv is not None:
            return Decimal("1") / inv
        raise FXRateNotFoundError(f"No FX rate for {b}/{q} on or before {as_of.isoformat()}")

    def convert(
        self,
        amount: Decimal | str | int,
        from_currency: str,
        to_currency: str,
        as_of: date,
    ) -> Decimal:
        amt = to_exact_decimal(amount)
        rate = self.get_rate(from_currency, to_currency, as_of)
        return quantize_money(amt * rate, to_currency)
