"""Reference implementation: Chart of Accounts and banker-rounded Decimal money utilities."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN

VALID_ACCOUNT_TYPES = frozenset({"ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"})
CURRENCY_PLACES: dict[str, int] = {"JPY": 0}


def validate_currency(currency: str) -> str:
    if not isinstance(currency, str) or len(currency.strip()) != 3 or not currency.strip().isalpha():
        raise ValueError(f"Invalid ISO currency code: {currency!r}")
    return currency.strip().upper()


def to_exact_decimal(value: Decimal | str | int) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"Float/bool disallowed for exact monetary arithmetic: {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal disallowed: {value!r}")
        return value
    if isinstance(value, (int, str)):
        try:
            dec = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal literal: {value!r}") from exc
        if not dec.is_finite():
            raise ValueError(f"Non-finite Decimal disallowed: {value!r}")
        return dec
    raise TypeError(f"Unsupported monetary value type: {type(value).__name__}")


def quantize_money(amount: Decimal | str | int, currency: str) -> Decimal:
    ccy = validate_currency(currency)
    dec = to_exact_decimal(amount)
    places = CURRENCY_PLACES.get(ccy, 2)
    quantum = Decimal("1") if places == 0 else Decimal("1").scaleb(-places)
    return dec.quantize(quantum, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class Account:
    code: str
    name: str
    account_type: str
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("Account code must be a non-empty string")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Account name must be a non-empty string")
        norm_type = str(self.account_type).strip().upper()
        if norm_type not in VALID_ACCOUNT_TYPES:
            raise ValueError(f"Invalid account_type: {self.account_type!r}")
        object.__setattr__(self, "account_type", norm_type)
        object.__setattr__(self, "currency", validate_currency(self.currency))


class ChartOfAccounts:
    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}

    def add_account(self, account: Account) -> None:
        if account.code in self._accounts:
            raise ValueError(f"Duplicate account code: {account.code!r}")
        self._accounts[account.code] = account

    def get(self, code: str) -> Account:
        if code not in self._accounts:
            raise KeyError(f"Unknown account code: {code!r}")
        return self._accounts[code]

    def all_accounts(self) -> list[Account]:
        return [self._accounts[k] for k in sorted(self._accounts)]
