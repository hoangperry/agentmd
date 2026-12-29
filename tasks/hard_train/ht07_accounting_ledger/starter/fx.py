"""Historical effective-date FX rates (incomplete starter)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal


class FXRateNotFoundError(ValueError):
    pass


class FXTable:
    def __init__(self) -> None:
        self._rates: dict[tuple[str, str], list[tuple[date, Decimal]]] = {}

    def add_rate(self, base: str, quote: str, rate: Decimal | str | int, effective_date: date) -> None:
        raise NotImplementedError("add_rate not implemented")

    def get_rate(self, base: str, quote: str, as_of: date) -> Decimal:
        raise NotImplementedError("get_rate not implemented")

    def convert(self, amount: Decimal | str | int, from_currency: str, to_currency: str, as_of: date) -> Decimal:
        raise NotImplementedError("convert not implemented")
