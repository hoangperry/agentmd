# Task: `ht07_accounting_ledger` — Double-Entry Multi-Currency Ledger

Implement a 4-file double-entry multi-currency accounting ledger (`accounts.py`, `fx.py`, `posting.py`, `reports.py`) using Python 3.11+ standard library only (`decimal.Decimal`, `datetime.date`, etc.; NO `eval()` or `exec()`).

## Strict Precision & Invariants
- ALL monetary amounts and FX rates MUST use `decimal.Decimal` (or integer/string inputs converted via `Decimal(str(...))`). **MUST reject raw `float` inputs with `TypeError` or `ValueError`** to prevent binary floating-point drift!
- Currency rounding MUST use **banker's rounding (`ROUND_HALF_EVEN`)** to currency minor units (`JPY` = `0` decimal places, all other 3-letter ISO currencies like `USD`, `EUR`, `GBP` = `2` decimal places).
- Every journal entry MUST be immutable once posted, and satisfy exact double-entry balance per currency: `sum(debits) == sum(credits)`.
- Reversing an entry MUST append a new immutable reversing journal entry (swapping debit/credit sides) rather than mutating or deleting the original entry, and MUST reject reversing the same entry twice (`ValueError`).

## Required Module APIs

### 1. `accounts.py`
- `VALID_ACCOUNT_TYPES = frozenset({"ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"})`
- `CURRENCY_PLACES: dict[str, int]` (`"JPY": 0`, default `2` for others)
- `quantize_money(amount: Decimal | str | int, currency: str) -> Decimal`:
  - Reject `float` or `bool` with `TypeError` (or `ValueError`).
  - Convert to `Decimal` and quantize using `ROUND_HALF_EVEN` to the currency's decimal places (`Decimal("1")` for `JPY`, `Decimal("0.01")` otherwise).
- `@dataclass(frozen=True) class Account`:
  - `code: str` (non-empty)
  - `name: str` (non-empty)
  - `account_type: str` (in `VALID_ACCOUNT_TYPES`, case-insensitive normalized uppercase)
  - `currency: str` (3-letter uppercase ISO code)
- `class ChartOfAccounts`:
  - `add_account(account: Account) -> None`: reject duplicate `code` with `ValueError`.
  - `get(code: str) -> Account`: raise `KeyError` if missing.
  - `all_accounts() -> list[Account]`: sorted by `code`.

### 2. `fx.py`
- `class FXRateNotFoundError(ValueError): pass`
- `class FXTable`:
  - `add_rate(base: str, quote: str, rate: Decimal | str | int, effective_date: date) -> None`:
    - Reject `float`/`bool` rates (`TypeError`) and non-positive rates (`ValueError`).
    - Store historical effective-date FX snapshot `(base, quote, effective_date) -> Decimal`.
  - `get_rate(base: str, quote: str, as_of: date) -> Decimal`:
    - If `base == quote`: return `Decimal("1")`.
    - Return the rate with the latest `effective_date <= as_of` for `(base, quote)`.
    - If no direct rate exists, support inverse lookup (`Decimal("1") / rate` for `(quote, base)` on latest `effective_date <= as_of`).
    - If neither exists on or before `as_of`, raise `FXRateNotFoundError`.
  - `convert(amount: Decimal | str | int, from_currency: str, to_currency: str, as_of: date) -> Decimal`:
    - Reject `float`/`bool`, multiply `Decimal(amount) * get_rate(from_currency, to_currency, as_of)`, and apply `quantize_money(..., to_currency)` (`ROUND_HALF_EVEN`).

### 3. `posting.py`
- `@dataclass(frozen=True) class PostingLine`:
  - `account_code: str`
  - `side: str` (`"DEBIT"` or `"CREDIT"`, case-insensitive normalized uppercase)
  - `amount: Decimal` (strictly positive `> 0`, rejects `float`/`bool`, quantized to currency)
  - `currency: str` (3-letter uppercase)
- `@dataclass(frozen=True) class JournalEntry`:
  - `entry_id: str`
  - `entry_date: date`
  - `description: str`
  - `lines: tuple[PostingLine, ...]`
  - `reverses_entry_id: str | None = None`
- `class Ledger`:
  - `Ledger(chart: ChartOfAccounts)`
  - `post(entry_id: str, entry_date: date, description: str, lines: Sequence[PostingLine]) -> JournalEntry`:
    - Reject duplicate `entry_id`, fewer than 2 lines, unknown account codes, currency mismatch between line and account, or unbalanced debits != credits (per currency!) with `ValueError`.
    - Append immutable `JournalEntry` and return it.
  - `reverse(entry_id: str, reversal_id: str, reversal_date: date, description: str | None = None) -> JournalEntry`:
    - Raise `ValueError` if `entry_id` does not exist, if `entry_id` was ALREADY reversed, or if `reversal_id` already exists.
    - Create and post a new immutable `JournalEntry` with every line's `side` flipped (`DEBIT <-> CREDIT`) and `reverses_entry_id = entry_id`, without mutating the original entry!
  - `entries() -> tuple[JournalEntry, ...]`: immutable snapshot of posted entries in posting order.

### 4. `reports.py`
- `trial_balance(ledger: Ledger, *, as_of: date | None = None, currency: str | None = None) -> dict[str, Any]`:
  - Compute per-account debit totals, credit totals, and net balance (`debits - credits`) for entries with `entry_date <= as_of` (all entries if `as_of is None`), optionally filtered to a single `currency`.
  - Return `{"as_of": ..., "by_currency": {ccy: {"accounts": {code: {"debits": Decimal, "credits": Decimal, "net": Decimal}}, "total_debits": Decimal, "total_credits": Decimal, "balanced": bool}}}` where `total_debits == total_credits` ALWAYS holds!
- `consolidated_trial_balance(ledger: Ledger, fx: FXTable, *, reporting_currency: str, as_of: date) -> dict[str, Any]`:
  - Convert each posted line (with `entry_date <= as_of`) into `reporting_currency` using the **historical FX rate on that line's `entry_date`** (NOT `as_of`!).
  - Return `{"reporting_currency": reporting_currency, "as_of": as_of.isoformat(), "accounts": {code: {"debits": Decimal, "credits": Decimal, "net": Decimal}}, "total_debits": Decimal, "total_credits": Decimal, "balanced": bool}`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
