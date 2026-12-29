"""Chart of accounts and money rounding (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

VALID_ACCOUNT_TYPES = frozenset({"ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"})
CURRENCY_PLACES = {"JPY": 0}


def quantize_money(amount: Decimal | str | int, currency: str) -> Decimal:
    # BUG: allows float and does not use ROUND_HALF_EVEN or JPY 0-decimal rule
    return Decimal(str(amount)).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class Account:
    code: str
    name: str
    account_type: str
    currency: str


class ChartOfAccounts:
    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}

    def add_account(self, account: Account) -> None:
        self._accounts[account.code] = account

    def get(self, code: str) -> Account:
        return self._accounts[code]

    def all_accounts(self) -> list[Account]:
        return [self._accounts[k] for k in sorted(self._accounts)]
