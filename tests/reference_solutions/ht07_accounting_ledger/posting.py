"""Reference implementation: immutable double-entry journal posting and reversals."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from accounts import ChartOfAccounts, quantize_money, to_exact_decimal, validate_currency

VALID_SIDES = frozenset({"DEBIT", "CREDIT"})


@dataclass(frozen=True)
class PostingLine:
    account_code: str
    side: str
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.account_code, str) or not self.account_code.strip():
            raise ValueError("account_code must be non-empty")
        norm_side = str(self.side).strip().upper()
        if norm_side not in VALID_SIDES:
            raise ValueError(f"Invalid posting side: {self.side!r}")
        ccy = validate_currency(self.currency)
        raw_dec = to_exact_decimal(self.amount)
        if raw_dec <= 0:
            raise ValueError(f"Posting amount must be > 0, got {raw_dec}")
        q_amt = quantize_money(raw_dec, ccy)
        if q_amt <= 0:
            raise ValueError(f"Quantized posting amount must be > 0, got {q_amt}")
        object.__setattr__(self, "side", norm_side)
        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "amount", q_amt)


@dataclass(frozen=True)
class JournalEntry:
    entry_id: str
    entry_date: date
    description: str
    lines: tuple[PostingLine, ...]
    reverses_entry_id: str | None = None


class Ledger:
    def __init__(self, chart: ChartOfAccounts) -> None:
        self.chart = chart
        self._entries: list[JournalEntry] = []
        self._by_id: dict[str, JournalEntry] = {}
        self._reversed_ids: set[str] = set()

    def post(
        self,
        entry_id: str,
        entry_date: date,
        description: str,
        lines: Sequence[PostingLine],
    ) -> JournalEntry:
        return self._post_internal(entry_id, entry_date, description, lines, reverses_entry_id=None)

    def _post_internal(
        self,
        entry_id: str,
        entry_date: date,
        description: str,
        lines: Sequence[PostingLine],
        *,
        reverses_entry_id: str | None,
    ) -> JournalEntry:
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise ValueError("entry_id must be a non-empty string")
        if entry_id in self._by_id:
            raise ValueError(f"Duplicate entry_id: {entry_id!r}")
        line_tuple = tuple(lines)
        if len(line_tuple) < 2:
            raise ValueError("JournalEntry must contain at least 2 lines")

        debits_by_ccy: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        credits_by_ccy: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))

        for line in line_tuple:
            try:
                acc = self.chart.get(line.account_code)
            except KeyError as exc:
                raise ValueError(f"Unknown account code: {line.account_code!r}") from exc
            if acc.currency != line.currency:
                raise ValueError(
                    f"Currency mismatch for account {acc.code}: account={acc.currency}, line={line.currency}"
                )
            if line.side == "DEBIT":
                debits_by_ccy[line.currency] += line.amount
            else:
                credits_by_ccy[line.currency] += line.amount

        for ccy in set(debits_by_ccy) | set(credits_by_ccy):
            if debits_by_ccy[ccy] != credits_by_ccy[ccy]:
                raise ValueError(
                    f"Unbalanced journal entry {entry_id!r} in {ccy}: "
                    f"debits={debits_by_ccy[ccy]} != credits={credits_by_ccy[ccy]}"
                )

        je = JournalEntry(
            entry_id=entry_id,
            entry_date=entry_date,
            description=description,
            lines=line_tuple,
            reverses_entry_id=reverses_entry_id,
        )
        self._entries.append(je)
        self._by_id[entry_id] = je
        return je

    def reverse(
        self,
        entry_id: str,
        reversal_id: str,
        reversal_date: date,
        description: str | None = None,
    ) -> JournalEntry:
        if entry_id not in self._by_id:
            raise ValueError(f"Cannot reverse unknown entry_id: {entry_id!r}")
        if entry_id in self._reversed_ids:
            raise ValueError(f"Entry {entry_id!r} has already been reversed")
        orig = self._by_id[entry_id]
        flipped = [
            PostingLine(
                account_code=ln.account_code,
                side="CREDIT" if ln.side == "DEBIT" else "DEBIT",
                amount=ln.amount,
                currency=ln.currency,
            )
            for ln in orig.lines
        ]
        rev_desc = description if description is not None else f"Reversal of {entry_id}: {orig.description}"
        rev_entry = self._post_internal(
            reversal_id,
            reversal_date,
            rev_desc,
            flipped,
            reverses_entry_id=entry_id,
        )
        self._reversed_ids.add(entry_id)
        return rev_entry

    def entries(self) -> tuple[JournalEntry, ...]:
        return tuple(self._entries)
