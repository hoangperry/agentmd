"""Strict Decimal money quantization and deterministic largest-remainder allocation."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP

CURRENCY_MINOR_UNITS: dict[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "JPY": 0,
    "BHD": 3,
    "KWD": 3,
}

_VALID_ROUNDINGS = {ROUND_HALF_EVEN, ROUND_HALF_UP}


def to_decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"float and bool are forbidden for Decimal money inputs: {value!r}")
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, str):
        try:
            d = Decimal(value.strip())
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal string: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported money value type: {type(value).__name__}")
    if not d.is_finite():
        raise ValueError(f"Non-finite decimal value: {d!r}")
    return d


def _unit_quantum(currency: str) -> tuple[int, Decimal]:
    if currency not in CURRENCY_MINOR_UNITS:
        raise ValueError(f"Unsupported currency: {currency!r}")
    scale = CURRENCY_MINOR_UNITS[currency]
    return scale, Decimal("1") if scale == 0 else Decimal("10") ** -scale


def quantize_money(amount: Decimal, currency: str, *, rounding: str = ROUND_HALF_EVEN) -> Decimal:
    if rounding not in _VALID_ROUNDINGS:
        raise ValueError(f"Unsupported rounding mode: {rounding!r}")
    d = to_decimal(amount)
    _, q = _unit_quantum(currency)
    return d.quantize(q, rounding=rounding)


def allocate_largest_remainder(
    total: Decimal,
    weights: Sequence[Decimal],
    currency: str,
) -> list[Decimal]:
    if not weights:
        raise ValueError("weights must be non-empty")
    w_dec = [to_decimal(w) for w in weights]
    if any(w < 0 for w in w_dec):
        raise ValueError("weights must be non-negative")
    w_sum = sum(w_dec, Decimal("0"))
    if w_sum <= 0:
        raise ValueError("sum(weights) must be > 0")

    scale, q = _unit_quantum(currency)
    total_q = quantize_money(to_decimal(total), currency)
    if total_q == 0:
        return [Decimal("0").quantize(q) for _ in w_dec]

    sign = -1 if total_q < 0 else 1
    abs_q = abs(total_q)
    factor = 10 ** scale
    total_minor = int((abs_q * factor).to_integral_exact())

    exact_shares = [(Decimal(total_minor) * w) / w_sum for w in w_dec]
    floors = [int(s) for s in exact_shares]
    remainders = [s - Decimal(f) for s, f in zip(exact_shares, floors)]

    leftover = total_minor - sum(floors)
    order = sorted(range(len(w_dec)), key=lambda idx: (-remainders[idx], idx))
    for idx in order[:leftover]:
        floors[idx] += 1

    return [(Decimal(sign * m) * q).quantize(q) for m in floors]
