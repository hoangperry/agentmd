"""Reference implementation: trial balance and historical-FX consolidated reporting."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from accounts import quantize_money, validate_currency
from fx import FXTable
from posting import Ledger


def trial_balance(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    filter_ccy = validate_currency(currency) if currency is not None else None
    per_ccy_acc: dict[str, dict[str, list[Decimal]]] = defaultdict(lambda: defaultdict(lambda: [Decimal("0"), Decimal("0")]))

    for entry in ledger.entries():
        if as_of is not None and entry.entry_date > as_of:
            continue
        for line in entry.lines:
            if filter_ccy is not None and line.currency != filter_ccy:
                continue
            bucket = per_ccy_acc[line.currency][line.account_code]
            if line.side == "DEBIT":
                bucket[0] += line.amount
            else:
                bucket[1] += line.amount

    by_currency: dict[str, Any] = {}
    for ccy in sorted(per_ccy_acc):
        accounts_out: dict[str, dict[str, Decimal]] = {}
        tot_d = quantize_money(Decimal("0"), ccy)
        tot_c = quantize_money(Decimal("0"), ccy)
        for code in sorted(per_ccy_acc[ccy]):
            d_amt = quantize_money(per_ccy_acc[ccy][code][0], ccy)
            c_amt = quantize_money(per_ccy_acc[ccy][code][1], ccy)
            net = quantize_money(d_amt - c_amt, ccy)
            accounts_out[code] = {"debits": d_amt, "credits": c_amt, "net": net}
            tot_d += d_amt
            tot_c += c_amt
        tot_d = quantize_money(tot_d, ccy)
        tot_c = quantize_money(tot_c, ccy)
        by_currency[ccy] = {
            "accounts": accounts_out,
            "total_debits": tot_d,
            "total_credits": tot_c,
            "balanced": tot_d == tot_c,
        }

    return {
        "as_of": as_of.isoformat() if as_of is not None else None,
        "by_currency": by_currency,
    }


def consolidated_trial_balance(
    ledger: Ledger,
    fx: FXTable,
    *,
    reporting_currency: str,
    as_of: date,
) -> dict[str, Any]:
    rep_ccy = validate_currency(reporting_currency)
    zero = quantize_money(Decimal("0"), rep_ccy)
    acc_totals: dict[str, list[Decimal]] = defaultdict(lambda: [zero, zero])

    for entry in ledger.entries():
        if entry.entry_date > as_of:
            continue
        for line in entry.lines:
            conv = fx.convert(line.amount, line.currency, rep_ccy, entry.entry_date)
            if line.side == "DEBIT":
                acc_totals[line.account_code][0] += conv
            else:
                acc_totals[line.account_code][1] += conv

    accounts_out: dict[str, dict[str, Decimal]] = {}
    tot_d = zero
    tot_c = zero
    for code in sorted(acc_totals):
        d_amt = quantize_money(acc_totals[code][0], rep_ccy)
        c_amt = quantize_money(acc_totals[code][1], rep_ccy)
        net = quantize_money(d_amt - c_amt, rep_ccy)
        accounts_out[code] = {"debits": d_amt, "credits": c_amt, "net": net}
        tot_d += d_amt
        tot_c += c_amt

    tot_d = quantize_money(tot_d, rep_ccy)
    tot_c = quantize_money(tot_c, rep_ccy)
    return {
        "reporting_currency": rep_ccy,
        "as_of": as_of.isoformat(),
        "accounts": accounts_out,
        "total_debits": tot_d,
        "total_credits": tot_c,
        "balanced": tot_d == tot_c,
    }
