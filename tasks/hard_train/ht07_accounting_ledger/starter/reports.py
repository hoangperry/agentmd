"""Trial balance and multi-currency reports (incomplete starter)."""

from __future__ import annotations

from datetime import date
from typing import Any

from fx import FXTable
from posting import Ledger


def trial_balance(ledger: Ledger, *, as_of: date | None = None, currency: str | None = None) -> dict[str, Any]:
    raise NotImplementedError("trial_balance not implemented")


def consolidated_trial_balance(
    ledger: Ledger,
    fx: FXTable,
    *,
    reporting_currency: str,
    as_of: date,
) -> dict[str, Any]:
    raise NotImplementedError("consolidated_trial_balance not implemented")
