"""Locked external verifier for ht07_accounting_ledger."""

from __future__ import annotations

import ast
import json
import sys
from datetime import date
from decimal import Decimal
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
    for fname in ("accounts.py", "fx.py", "posting.py", "reports.py"):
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
        import accounts as mod_acc  # type: ignore
        import fx as mod_fx  # type: ignore
        import posting as mod_post  # type: ignore
        import reports as mod_rep  # type: ignore
    except Exception as exc:
        return _emit(False, 0, 1, "runtime_or_syntax", f"Import error: {exc}")

    try:
        # 1. Float rejection (no binary float drift allowed)
        float_rej = False
        try:
            mod_acc.quantize_money(0.1 + 0.2, "USD")  # type: ignore
        except (TypeError, ValueError):
            float_rej = True
        check(float_rej, "quantize_money did not reject raw float")

        # 2. Banker's rounding (ROUND_HALF_EVEN) for USD (2dp) and JPY (0dp)
        check(mod_acc.quantize_money(Decimal("2.345"), "USD") == Decimal("2.34"), "Banker rounding 2.345 -> 2.34 failed")
        check(mod_acc.quantize_money(Decimal("2.355"), "USD") == Decimal("2.36"), "Banker rounding 2.355 -> 2.36 failed")
        check(mod_acc.quantize_money(Decimal("100.5"), "JPY") == Decimal("100"), "JPY banker rounding 100.5 -> 100 failed")
        check(mod_acc.quantize_money(Decimal("101.5"), "JPY") == Decimal("102"), "JPY banker rounding 101.5 -> 102 failed")

        # 3. Chart of accounts duplicate rejection
        chart = mod_acc.ChartOfAccounts()
        chart.add_account(mod_acc.Account("1000", "Cash USD", "ASSET", "USD"))
        chart.add_account(mod_acc.Account("1010", "Cash EUR", "ASSET", "EUR"))
        chart.add_account(mod_acc.Account("4000", "Sales USD", "REVENUE", "USD"))
        chart.add_account(mod_acc.Account("4010", "Sales EUR", "REVENUE", "EUR"))
        chart.add_account(mod_acc.Account("5000", "Expense USD", "EXPENSE", "USD"))
        dup_acc = False
        try:
            chart.add_account(mod_acc.Account("1000", "Dup", "ASSET", "USD"))
        except ValueError:
            dup_acc = True
        check(dup_acc, "Duplicate account code not rejected")

        # 4. Double-entry unbalanced posting rejected & currency mismatch rejected
        ledger = mod_post.Ledger(chart)
        unbal = False
        try:
            ledger.post(
                "BAD-1",
                date(2026, 1, 1),
                "Unbalanced",
                [
                    mod_post.PostingLine("1000", "DEBIT", Decimal("100.00"), "USD"),
                    mod_post.PostingLine("4000", "CREDIT", Decimal("99.99"), "USD"),
                ],
            )
        except ValueError:
            unbal = True
        check(unbal, "Unbalanced journal entry was not rejected")

        ccy_mismatch = False
        try:
            ledger.post(
                "BAD-2",
                date(2026, 1, 1),
                "Wrong ccy",
                [
                    mod_post.PostingLine("1000", "DEBIT", Decimal("10.00"), "EUR"),
                    mod_post.PostingLine("4010", "CREDIT", Decimal("10.00"), "EUR"),
                ],
            )
        except ValueError:
            ccy_mismatch = True
        check(ccy_mismatch, "Account/line currency mismatch was not rejected")

        # 5. Decimal exactness (0.10 + 0.20 == 0.30 exactly) & multi-currency posting
        ledger.post(
            "JE-1",
            date(2026, 1, 10),
            "Exact cents",
            [
                mod_post.PostingLine("1000", "DEBIT", Decimal("0.10"), "USD"),
                mod_post.PostingLine("1000", "DEBIT", Decimal("0.20"), "USD"),
                mod_post.PostingLine("4000", "CREDIT", Decimal("0.30"), "USD"),
            ],
        )
        ledger.post(
            "JE-2",
            date(2026, 1, 15),
            "EUR sale Jan",
            [
                mod_post.PostingLine("1010", "DEBIT", Decimal("100.00"), "EUR"),
                mod_post.PostingLine("4010", "CREDIT", Decimal("100.00"), "EUR"),
            ],
        )
        ledger.post(
            "JE-3",
            date(2026, 2, 10),
            "EUR sale Feb",
            [
                mod_post.PostingLine("1010", "DEBIT", Decimal("100.00"), "EUR"),
                mod_post.PostingLine("4010", "CREDIT", Decimal("100.00"), "EUR"),
            ],
        )

        # 6. Immutable reversing entry & double-reversal rejection
        ledger.post(
            "JE-ERR",
            date(2026, 1, 20),
            "Wrong expense",
            [
                mod_post.PostingLine("5000", "DEBIT", Decimal("50.00"), "USD"),
                mod_post.PostingLine("1000", "CREDIT", Decimal("50.00"), "USD"),
            ],
        )
        rev = ledger.reverse("JE-ERR", "JE-ERR-REV", date(2026, 1, 21))
        check(
            rev.reverses_entry_id == "JE-ERR" and len(ledger.entries()) == 5,
            f"Reversal did not append immutable entry: len={len(ledger.entries())}",
        )
        dup_rev = False
        try:
            ledger.reverse("JE-ERR", "JE-ERR-REV2", date(2026, 1, 22))
        except ValueError:
            dup_rev = True
        check(dup_rev, "Double reversal of same entry was not rejected")

        # 7. Trial balance invariant (total_debits == total_credits) & reversal nets to 0
        tb = mod_rep.trial_balance(ledger, as_of=date(2026, 2, 28))
        usd_tb = tb["by_currency"]["USD"]
        eur_tb = tb["by_currency"]["EUR"]
        check(
            usd_tb["balanced"] is True
            and usd_tb["total_debits"] == usd_tb["total_credits"] == Decimal("100.30")
            and usd_tb["accounts"]["5000"]["net"] == Decimal("0.00")
            and usd_tb["accounts"]["1000"]["net"] == Decimal("0.30"),
            f"USD trial balance wrong: {usd_tb}",
        )
        check(
            eur_tb["balanced"] is True
            and eur_tb["total_debits"] == eur_tb["total_credits"] == Decimal("200.00"),
            f"EUR trial balance wrong: {eur_tb}",
        )

        # 8. Historical effective-date FX snapshots + inverse lookup + missing-date error
        fx = mod_fx.FXTable()
        fx.add_rate("EUR", "USD", Decimal("1.10"), date(2026, 1, 1))
        fx.add_rate("EUR", "USD", Decimal("1.25"), date(2026, 2, 1))
        check(fx.get_rate("EUR", "USD", date(2026, 1, 15)) == Decimal("1.10"), "Jan FX snapshot wrong")
        check(fx.get_rate("EUR", "USD", date(2026, 2, 10)) == Decimal("1.25"), "Feb FX snapshot wrong")
        check(fx.convert(Decimal("110.00"), "USD", "EUR", date(2026, 1, 15)) == Decimal("100.00"), "Inverse FX conversion wrong")
        missing_fx = False
        try:
            fx.get_rate("EUR", "USD", date(2025, 12, 31))
        except mod_fx.FXRateNotFoundError:
            missing_fx = True
        check(missing_fx, "FX query before earliest effective_date did not raise FXRateNotFoundError")

        # 9. Consolidated trial balance uses HISTORICAL entry_date FX (100*1.10 + 100*1.25 = 235.00 EUR->USD + 100.30 USD = 335.30)
        ctb = mod_rep.consolidated_trial_balance(ledger, fx, reporting_currency="USD", as_of=date(2026, 2, 28))
        check(
            ctb["balanced"] is True
            and ctb["total_debits"] == ctb["total_credits"] == Decimal("335.30")
            and ctb["accounts"]["1010"]["debits"] == Decimal("235.00"),
            f"Consolidated historical FX trial balance wrong: {ctb}",
        )

        # 10. Workspace cleanliness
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
    return _emit(True, ok, total, "", "All accounting ledger assertions passed")


if __name__ == "__main__":
    raise SystemExit(main())
