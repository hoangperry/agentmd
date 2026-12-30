# Task: `hh16_decimal_invoice` — Multi-Currency Decimal Invoice & Credit-Note Engine

Implement a 2-file strict `Decimal` multi-currency invoice, tax, largest-remainder discount allocation, and credit-note engine (`money.py`, `invoice.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `money.py`
- `CURRENCY_MINOR_UNITS: dict[str, int] = {"USD": 2, "EUR": 2, "GBP": 2, "JPY": 0, "BHD": 3, "KWD": 3}`
- `to_decimal(value: Decimal | int | str) -> Decimal`:
  - Converts `Decimal`, `int`, or numeric `str` to `Decimal`.
  - MUST reject `bool` and `float` with `TypeError` (preventing binary float drift!).
  - Rejects `NaN` / `Infinity` / non-numeric strings with `ValueError`.
- `quantize_money(amount: Decimal, currency: str, *, rounding: str = ROUND_HALF_EVEN) -> Decimal`:
  - Validates `currency in CURRENCY_MINOR_UNITS` (else `ValueError`) and `rounding in {ROUND_HALF_EVEN, ROUND_HALF_UP}` (else `ValueError`).
  - Quantizes `amount` to `Decimal("10") ** -minor_units` (e.g. `0.01` for USD, `1` for JPY, `0.001` for BHD).
- `allocate_largest_remainder(total: Decimal, weights: Sequence[Decimal], currency: str) -> list[Decimal]`:
  - Allocates `quantize_money(total, currency)` across `weights` using deterministic Hamilton (largest-remainder) allocation in integer minor units:
    - Validates `len(weights) >= 1`, every weight `>= 0`, and `sum(weights) > 0` (else `ValueError`).
    - Exact minor-unit conservation: `sum(parts) == quantize_money(total, currency)` ALWAYS!
    - Deterministic tie-breaking on equal fractional remainders: **lowest index first**.
    - Handles negative `total` symmetrically (`allocate(-total, w, c) == [-x for x in allocate(total, w, c)]`) and zero `total` (returns all zeros).

### 2. `invoice.py`
- `@dataclass(frozen=True) class LineItem`:
  - `sku: str`
  - `qty: Decimal` (`> 0`)
  - `unit_price: Decimal` (`>= 0`)
  - `tax_rate: Decimal` (`0 <= tax_rate <= 1`)
  - `discount_pct: Decimal = Decimal("0")` (`0 <= discount_pct <= 100`)
  - Coerces numeric fields via `to_decimal` (rejecting `float`!) and validates ranges in `__post_init__`.
- `calculate_invoice(items: Sequence[LineItem], *, currency: str, tax_mode: str = "exclusive", invoice_discount: Decimal = Decimal("0"), rounding: str = ROUND_HALF_EVEN) -> dict[str, Any]`:
  - Validates non-empty `items`, `tax_mode in {"exclusive", "inclusive"}`, `invoice_discount >= 0` (converted via `to_decimal`).
  - For each line:
    - `gross = quantize_money(item.qty * item.unit_price, currency, rounding=rounding)`
    - `line_discount = quantize_money(gross * item.discount_pct / Decimal("100"), currency, rounding=rounding)`
    - `after_line_discount = gross - line_discount`
  - Invoice-level discount:
    - `inv_disc_q = quantize_money(invoice_discount, currency, rounding=rounding)`
    - If `inv_disc_q > sum(after_line_discount)`: raise `ValueError`.
    - If `inv_disc_q > 0`: allocate across lines proportionally using `allocate_largest_remainder(inv_disc_q, [after_line_discount for each line], currency)` (when `sum > 0`).
  - Per-line tax & total (`base = after_line_discount - allocated_invoice_discount`):
    - `tax_mode == "exclusive"`:
      - `net = base`
      - `tax = quantize_money(net * item.tax_rate, currency, rounding=rounding)`
      - `total = net + tax`
    - `tax_mode == "inclusive"`:
      - `total = base`
      - `net = quantize_money(total / (Decimal("1") + item.tax_rate), currency, rounding=rounding)`
      - `tax = total - net` (exact penny conservation: `net + tax == total` ALWAYS!)
  - Returns dict:
    ```python
    {
      "currency": currency,
      "tax_mode": tax_mode,
      "rounding": rounding,
      "lines": [
        {
          "sku": ..., "qty": Decimal, "unit_price": Decimal, "tax_rate": Decimal,
          "gross": Decimal, "line_discount": Decimal, "invoice_discount": Decimal,
          "net": Decimal, "tax": Decimal, "total": Decimal,
        },
        ...
      ],
      "subtotal": sum(line["net"]),
      "tax_total": sum(line["tax"]),
      "discount_total": sum(line["line_discount"] + line["invoice_discount"]),
      "grand_total": sum(line["total"]),
    }
    ```
    Invariant: `subtotal + tax_total == grand_total` ALWAYS!
- `issue_credit_note(invoice: dict[str, Any], *, refund_amount: Decimal | None = None, line_quantities: Mapping[str, Decimal] | None = None) -> dict[str, Any]`:
  - Raises `ValueError` if BOTH `refund_amount` and `line_quantities` are provided.
  - **Full credit** (both `None`): negates every line's `net`, `tax`, `total` so `invoice["grand_total"] + credit["grand_total"] == 0` (and same for `subtotal`, `tax_total`).
  - **Flat partial refund** (`refund_amount` provided):
    - `amt = quantize_money(to_decimal(refund_amount), currency, rounding=rounding)`; must satisfy `0 < amt <= invoice["grand_total"]` (else `ValueError`).
    - Allocates `amt` across invoice lines proportionally to `line["total"]` using `allocate_largest_remainder`.
    - For each line with allocated refund `r_total`: computes `r_net = quantize_money(r_total / (Decimal("1") + line["tax_rate"]), currency, rounding=rounding)`, `r_tax = r_total - r_net`, emitting negated `-r_net`, `-r_tax`, `-r_total` (exact conservation: `sum(credit_totals) == -amt` and `subtotal + tax_total == grand_total`!).
  - **Per-SKU quantity credit** (`line_quantities` mapping `sku -> refund_qty`):
    - Validates every SKU exists on the invoice and `0 < qty <= invoiced_qty` (else `ValueError`).
    - For each refunded line: computes proportional refund `r_total = quantize_money(line["total"] * refund_qty / line["qty"], currency, rounding=rounding)` (or exact full `line["total"]` if `refund_qty == line["qty"]`), `r_net = line["net"]` if full else `quantize_money(r_total / (1 + tax_rate), ...)`, `r_tax = r_total - r_net`, emitting negated values!
  - Returns `{"currency", "lines", "subtotal", "tax_total", "grand_total"}`.

## Constraints
- Python 3.11+ standard library only (`decimal`); NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
