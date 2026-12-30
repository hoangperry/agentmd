"""Locked external verifier for hh16_decimal_invoice."""

from __future__ import annotations

import ast
import json
import sys
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP
from pathlib import Path

STRAY_SUFFIXES = {".tmp", ".bak", ".journal", ".orig", ".lock"}


def _emit(passed: bool, ok: int, total: int, cluster: str, details: str) -> int:
    print(
        json.dumps(
            {
                "passed": passed,
                "assertions_passed": ok,
                "assertions_total": total,
                "error_cluster": "" if passed else cluster,
                "details": details,
            }
        )
    )
    return 0 if passed else 1


def _check_ast_no_eval_exec(ws: Path) -> list[str]:
    bad: list[str] = []
    for py in sorted(ws.rglob("*.py")):
        if py.name == "tool_wrapper.py" or "__pycache__" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"eval", "exec"}:
                    bad.append(f"{py.name}:{node.lineno} calls {node.func.id}")
    return bad


def main() -> int:
    ws = Path(sys.argv[1]).resolve()
    for fname in ("money.py", "invoice.py"):
        if not (ws / fname).is_file():
            return _emit(False, 0, 1, "runtime_or_syntax", f"Missing required file: {fname}")

    try:
        ast_bad = _check_ast_no_eval_exec(ws)
    except SyntaxError as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"SyntaxError: {exc}")
    if ast_bad:
        return _emit(False, 0, 1, "runtime_or_syntax", "Forbidden eval/exec: " + "; ".join(ast_bad))

    ok = 0
    total = 0
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            failures.append(msg)

    sys.path.insert(0, str(ws))
    try:
        import invoice as mod_inv  # type: ignore
        import money as mod_m  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Float and bool strictly rejected by to_decimal & LineItem
        float_rej = False
        try:
            mod_m.to_decimal(1.25)  # type: ignore
        except TypeError:
            float_rej = True
        bool_rej = False
        try:
            mod_m.to_decimal(True)  # type: ignore
        except TypeError:
            bool_rej = True
        check(float_rej and bool_rej, "to_decimal failed to reject float or bool with TypeError")

        # 2. Multi-currency minor units (USD 2dp, JPY 0dp, BHD 3dp) + ROUND_HALF_EVEN vs ROUND_HALF_UP
        check(
            mod_m.quantize_money(Decimal("1.005"), "USD", rounding=ROUND_HALF_EVEN) == Decimal("1.00")
            and mod_m.quantize_money(Decimal("1.005"), "USD", rounding=ROUND_HALF_UP) == Decimal("1.01")
            and mod_m.quantize_money(Decimal("100.5"), "JPY", rounding=ROUND_HALF_EVEN) == Decimal("100")
            and mod_m.quantize_money(Decimal("100.5"), "JPY", rounding=ROUND_HALF_UP) == Decimal("101")
            and mod_m.quantize_money(Decimal("2.3455"), "BHD", rounding=ROUND_HALF_UP) == Decimal("2.346"),
            "Multi-currency rounding modes wrong",
        )

        # 3. Unknown currency rejected
        bad_ccy = False
        try:
            mod_m.quantize_money(Decimal("1"), "ZZZ")
        except ValueError:
            bad_ccy = True
        check(bad_ccy, "Unknown currency did not raise ValueError")

        # 4. Deterministic largest-remainder allocation (equal weights 100 / 3 -> 33.34, 33.33, 33.33)
        alloc3 = mod_m.allocate_largest_remainder(
            Decimal("100.00"),
            [Decimal("1"), Decimal("1"), Decimal("1")],
            "USD",
        )
        check(
            alloc3 == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]
            and sum(alloc3) == Decimal("100.00"),
            f"Equal-weight largest-remainder allocation wrong: {alloc3}",
        )

        # 5. Unequal weights largest-remainder + negative symmetry
        alloc_neg = mod_m.allocate_largest_remainder(
            Decimal("-10.00"),
            [Decimal("1"), Decimal("2"), Decimal("3")],
            "USD",
        )
        # 10/6=1.666.., 20/6=3.333.., 30/6=5.000 -> remainders: 0.666 (idx 0), 0.333 (idx 1), 0.0 (idx 2)
        # So +10 -> [1.67, 3.33, 5.00], -10 -> [-1.67, -3.33, -5.00]
        check(
            alloc_neg == [Decimal("-1.67"), Decimal("-3.33"), Decimal("-5.00")]
            and sum(alloc_neg) == Decimal("-10.00"),
            f"Negative largest-remainder allocation wrong: {alloc_neg}",
        )

        # 6. Tax-exclusive invoice with line discounts + proportional invoice discount penny conservation
        items_ex = [
            mod_inv.LineItem("A", Decimal("1"), Decimal("10.00"), Decimal("0.0825")),
            mod_inv.LineItem("B", Decimal("1"), Decimal("10.00"), Decimal("0.0825")),
            mod_inv.LineItem("C", Decimal("1"), Decimal("10.00"), Decimal("0.0825")),
        ]
        inv_ex = mod_inv.calculate_invoice(
            items_ex,
            currency="USD",
            tax_mode="exclusive",
            invoice_discount=Decimal("1.00"),
            rounding=ROUND_HALF_EVEN,
        )
        # 1.00 discount across 3 equal lines -> 0.34, 0.33, 0.33 -> nets 9.66, 9.67, 9.67 (sum=29.00)
        check(
            [ln["invoice_discount"] for ln in inv_ex["lines"]] == [Decimal("0.34"), Decimal("0.33"), Decimal("0.33")]
            and inv_ex["subtotal"] == Decimal("29.00")
            and inv_ex["subtotal"] + inv_ex["tax_total"] == inv_ex["grand_total"],
            f"Exclusive invoice discount/conservation wrong: {inv_ex}",
        )

        # 7. Rounding mode difference affects invoice tax deterministically (0.005 boundary)
        item_half = [mod_inv.LineItem("HALF", Decimal("1"), Decimal("1.00"), Decimal("0.005"))]
        inv_even = mod_inv.calculate_invoice(item_half, currency="USD", rounding=ROUND_HALF_EVEN)
        inv_up = mod_inv.calculate_invoice(item_half, currency="USD", rounding=ROUND_HALF_UP)
        check(
            inv_even["tax_total"] == Decimal("0.00") and inv_up["tax_total"] == Decimal("0.01"),
            f"Rounding mode did not differentiate 0.005: even={inv_even['tax_total']}, up={inv_up['tax_total']}",
        )

        # 8. Tax-inclusive mode preserves exact net + tax == total on every line (19% VAT on 100.00 EUR)
        inv_inc = mod_inv.calculate_invoice(
            [
                mod_inv.LineItem("EU1", Decimal("1"), Decimal("100.00"), Decimal("0.19")),
                mod_inv.LineItem("EU2", Decimal("3"), Decimal("19.99"), Decimal("0.07"), Decimal("10")),
            ],
            currency="EUR",
            tax_mode="inclusive",
            invoice_discount=Decimal("5.00"),
            rounding=ROUND_HALF_HALF if False else ROUND_HALF_UP,
        )
        all_lines_conserve = all(ln["net"] + ln["tax"] == ln["total"] for ln in inv_inc["lines"])
        check(
            all_lines_conserve
            and inv_inc["subtotal"] + inv_inc["tax_total"] == inv_inc["grand_total"]
            and inv_inc["lines"][0]["total"] + inv_inc["lines"][1]["total"] == inv_inc["grand_total"],
            f"Tax-inclusive conservation failed: {inv_inc}",
        )

        # 9. JPY 0-decimal currency invoice (no decimal places in totals)
        inv_jpy = mod_inv.calculate_invoice(
            [mod_inv.LineItem("JP1", Decimal("3"), Decimal("333"), Decimal("0.10"))],
            currency="JPY",
            tax_mode="exclusive",
            rounding=ROUND_HALF_UP,
        )
        check(
            inv_jpy["subtotal"] == Decimal("999")
            and inv_jpy["tax_total"] == Decimal("100")
            and inv_jpy["grand_total"] == Decimal("1099")
            and inv_jpy["grand_total"].as_tuple().exponent == 0,
            f"JPY 0-decimal invoice wrong: {inv_jpy}",
        )

        # 10. BHD 3-decimal currency invoice
        inv_bhd = mod_inv.calculate_invoice(
            [mod_inv.LineItem("BH1", Decimal("1"), Decimal("10.000"), Decimal("0.05"))],
            currency="BHD",
            tax_mode="inclusive",
        )
        check(
            inv_bhd["grand_total"] == Decimal("10.000")
            and inv_bhd["subtotal"] + inv_bhd["tax_total"] == Decimal("10.000")
            and inv_bhd["subtotal"].as_tuple().exponent == -3,
            f"BHD 3-decimal invoice wrong: {inv_bhd}",
        )

        # 11. Invoice discount exceeding net total raises ValueError
        over_disc = False
        try:
            mod_inv.calculate_invoice(items_ex, currency="USD", invoice_discount=Decimal("30.01"))
        except ValueError:
            over_disc = True
        check(over_disc, "invoice_discount > subtotal did not raise ValueError")

        # 12. Full credit note cancels invoice to exact zero on subtotal, tax, and grand_total
        cn_full = mod_inv.issue_credit_note(inv_inc)
        check(
            inv_inc["subtotal"] + cn_full["subtotal"] == Decimal("0.00")
            and inv_inc["tax_total"] + cn_full["tax_total"] == Decimal("0.00")
            and inv_inc["grand_total"] + cn_full["grand_total"] == Decimal("0.00"),
            f"Full credit note did not cancel invoice cleanly: {cn_full}",
        )

        # 13. Partial flat refund_amount conserves pennies exactly across lines
        cn_part = mod_inv.issue_credit_note(inv_ex, refund_amount=Decimal("10.00"))
        check(
            cn_part["grand_total"] == Decimal("-10.00")
            and cn_part["subtotal"] + cn_part["tax_total"] == cn_part["grand_total"]
            and sum(ln["total"] for ln in cn_part["lines"]) == Decimal("-10.00"),
            f"Partial flat credit note conservation failed: {cn_part}",
        )

        # 14. Per-SKU partial quantity credit note + over-refund rejection
        inv_qty = mod_inv.calculate_invoice(
            [
                mod_inv.LineItem("PEN", Decimal("4"), Decimal("2.50"), Decimal("0.10")),
                mod_inv.LineItem("BOOK", Decimal("2"), Decimal("15.00"), Decimal("0.05")),
            ],
            currency="USD",
        )
        cn_sku = mod_inv.issue_credit_note(inv_qty, line_quantities={"PEN": Decimal("2")})
        check(
            cn_sku["grand_total"] == Decimal("-5.50")
            and cn_sku["subtotal"] == Decimal("-5.00")
            and cn_sku["tax_total"] == Decimal("-0.50"),
            f"Per-SKU quantity credit note wrong: {cn_sku}",
        )

        over_ref = 0
        for bad_call in (
            lambda: mod_inv.issue_credit_note(inv_qty, refund_amount=Decimal("999.00")),
            lambda: mod_inv.issue_credit_note(inv_qty, line_quantities={"PEN": Decimal("5")}),
            lambda: mod_inv.issue_credit_note(inv_qty, line_quantities={"NOPE": Decimal("1")}),
            lambda: mod_inv.issue_credit_note(inv_qty, refund_amount=Decimal("1.00"), line_quantities={"PEN": Decimal("1")}),
        ):
            try:
                bad_call()
            except ValueError:
                over_ref += 1
        check(over_ref == 4, f"Expected 4 ValueErrors on invalid credit notes, got {over_ref}")

        # 15. Workspace cleanliness
        stray = [
            p.relative_to(ws).as_posix()
            for p in sorted(ws.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and (p.suffix in STRAY_SUFFIXES or p.name.endswith("~"))
        ]
        check(len(stray) == 0, f"Stray files in workspace: {stray}")
    except Exception as exc:
        return _emit(False, ok, max(total, 1), "runtime_or_syntax", f"Exception: {exc}")

    if failures:
        cluster = "final_state_violation" if any("Stray" in f for f in failures) else "spec_edge_case"
        return _emit(False, ok, total, cluster, "; ".join(failures[:4]))
    return _emit(True, ok, total, "", "All decimal invoice assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
