"""Multi-currency Decimal invoice and credit-note engine with strict penny conservation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any

from money import allocate_largest_remainder, quantize_money, to_decimal


@dataclass(frozen=True)
class LineItem:
    sku: str
    qty: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    discount_pct: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if not self.sku or not isinstance(self.sku, str):
            raise ValueError("sku must be a non-empty string")
        qty_d = to_decimal(self.qty)
        price_d = to_decimal(self.unit_price)
        tax_d = to_decimal(self.tax_rate)
        disc_d = to_decimal(self.discount_pct)
        if qty_d <= 0:
            raise ValueError("qty must be > 0")
        if price_d < 0:
            raise ValueError("unit_price must be >= 0")
        if not (Decimal("0") <= tax_d <= Decimal("1")):
            raise ValueError("tax_rate must be in [0, 1]")
        if not (Decimal("0") <= disc_d <= Decimal("100")):
            raise ValueError("discount_pct must be in [0, 100]")
        object.__setattr__(self, "qty", qty_d)
        object.__setattr__(self, "unit_price", price_d)
        object.__setattr__(self, "tax_rate", tax_d)
        object.__setattr__(self, "discount_pct", disc_d)


def calculate_invoice(
    items: Sequence[LineItem],
    *,
    currency: str,
    tax_mode: str = "exclusive",
    invoice_discount: Decimal = Decimal("0"),
    rounding: str = ROUND_HALF_EVEN,
) -> dict[str, Any]:
    if not items:
        raise ValueError("items must be non-empty")
    if tax_mode not in {"exclusive", "inclusive"}:
        raise ValueError(f"Invalid tax_mode: {tax_mode!r}")

    zero = quantize_money(Decimal("0"), currency, rounding=rounding)
    inv_disc_raw = to_decimal(invoice_discount)
    if inv_disc_raw < 0:
        raise ValueError("invoice_discount must be >= 0")
    inv_disc_q = quantize_money(inv_disc_raw, currency, rounding=rounding)

    prelim: list[tuple[LineItem, Decimal, Decimal, Decimal]] = []
    for item in items:
        gross = quantize_money(item.qty * item.unit_price, currency, rounding=rounding)
        line_disc = quantize_money(
            gross * item.discount_pct / Decimal("100"), currency, rounding=rounding
        )
        after_line = gross - line_disc
        prelim.append((item, gross, line_disc, after_line))

    sum_after_line = sum((p[3] for p in prelim), zero)
    if inv_disc_q > sum_after_line:
        raise ValueError("invoice_discount exceeds sum of post-line-discount totals")

    if inv_disc_q > 0 and sum_after_line > 0:
        alloc_discs = allocate_largest_remainder(
            inv_disc_q, [p[3] for p in prelim], currency
        )
    else:
        alloc_discs = [zero for _ in prelim]

    lines_out: list[dict[str, Any]] = []
    for (item, gross, line_disc, after_line), alloc_disc in zip(prelim, alloc_discs):
        base = after_line - alloc_disc
        if tax_mode == "exclusive":
            net = base
            tax = quantize_money(net * item.tax_rate, currency, rounding=rounding)
            total = net + tax
        else:
            total = base
            net = quantize_money(
                total / (Decimal("1") + item.tax_rate), currency, rounding=rounding
            )
            tax = total - net
        lines_out.append(
            {
                "sku": item.sku,
                "qty": item.qty,
                "unit_price": item.unit_price,
                "tax_rate": item.tax_rate,
                "gross": gross,
                "line_discount": line_disc,
                "invoice_discount": alloc_disc,
                "net": net,
                "tax": tax,
                "total": total,
            }
        )

    subtotal = sum((ln["net"] for ln in lines_out), zero)
    tax_total = sum((ln["tax"] for ln in lines_out), zero)
    discount_total = sum((ln["line_discount"] + ln["invoice_discount"] for ln in lines_out), zero)
    grand_total = sum((ln["total"] for ln in lines_out), zero)

    return {
        "currency": currency,
        "tax_mode": tax_mode,
        "rounding": rounding,
        "lines": lines_out,
        "subtotal": subtotal,
        "tax_total": tax_total,
        "discount_total": discount_total,
        "grand_total": grand_total,
    }


def issue_credit_note(
    invoice: dict[str, Any],
    *,
    refund_amount: Decimal | None = None,
    line_quantities: Mapping[str, Decimal] | None = None,
) -> dict[str, Any]:
    if refund_amount is not None and line_quantities is not None:
        raise ValueError("Specify at most one of refund_amount or line_quantities")

    currency = str(invoice["currency"])
    rounding = str(invoice.get("rounding", ROUND_HALF_EVEN))
    zero = quantize_money(Decimal("0"), currency, rounding=rounding)
    inv_lines: list[dict[str, Any]] = invoice["lines"]

    credit_lines: list[dict[str, Any]] = []

    if refund_amount is None and line_quantities is None:
        for ln in inv_lines:
            credit_lines.append(
                {
                    "sku": ln["sku"],
                    "qty": -ln["qty"],
                    "net": -ln["net"],
                    "tax": -ln["tax"],
                    "total": -ln["total"],
                }
            )
    elif refund_amount is not None:
        amt = quantize_money(to_decimal(refund_amount), currency, rounding=rounding)
        if amt <= 0 or amt > invoice["grand_total"]:
            raise ValueError(f"refund_amount must be in (0, {invoice['grand_total']}], got {amt}")
        weights = [ln["total"] for ln in inv_lines]
        allocs = allocate_largest_remainder(amt, weights, currency)
        for ln, r_total in zip(inv_lines, allocs):
            if r_total == 0:
                r_net = zero
                r_tax = zero
            elif r_total == ln["total"]:
                r_net = ln["net"]
                r_tax = ln["tax"]
            else:
                r_net = quantize_money(
                    r_total / (Decimal("1") + ln["tax_rate"]), currency, rounding=rounding
                )
                r_tax = r_total - r_net
            credit_lines.append(
                {
                    "sku": ln["sku"],
                    "qty": Decimal("0"),
                    "net": -r_net,
                    "tax": -r_tax,
                    "total": -r_total,
                }
            )
    else:
        assert line_quantities is not None
        if not line_quantities:
            raise ValueError("line_quantities must be non-empty")
        by_sku = {ln["sku"]: ln for ln in inv_lines}
        for sku, raw_q in line_quantities.items():
            if sku not in by_sku:
                raise ValueError(f"Unknown SKU in credit note: {sku!r}")
            rq = to_decimal(raw_q)
            ln = by_sku[sku]
            if rq <= 0 or rq > ln["qty"]:
                raise ValueError(f"Refund qty for {sku!r} must be in (0, {ln['qty']}], got {rq}")
            if rq == ln["qty"]:
                r_net = ln["net"]
                r_tax = ln["tax"]
                r_total = ln["total"]
            else:
                r_total = quantize_money(
                    ln["total"] * rq / ln["qty"], currency, rounding=rounding
                )
                r_net = quantize_money(
                    r_total / (Decimal("1") + ln["tax_rate"]), currency, rounding=rounding
                )
                r_tax = r_total - r_net
            credit_lines.append(
                {
                    "sku": sku,
                    "qty": -rq,
                    "net": -r_net,
                    "tax": -r_tax,
                    "total": -r_total,
                }
            )

    subtotal = sum((ln["net"] for ln in credit_lines), zero)
    tax_total = sum((ln["tax"] for ln in credit_lines), zero)
    grand_total = sum((ln["total"] for ln in credit_lines), zero)
    return {
        "currency": currency,
        "lines": credit_lines,
        "subtotal": subtotal,
        "tax_total": tax_total,
        "grand_total": grand_total,
    }
