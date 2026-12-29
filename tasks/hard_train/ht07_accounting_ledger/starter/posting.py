"""Double-entry journal posting (incomplete starter)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from accounts import ChartOfAccounts


@dataclass(frozen=True)
class PostingLine:
    account_code: str
    side: str
    amount: Decimal
    currency: str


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

    def post(self, entry_id: str, entry_date: date, description: str, lines: Sequence[PostingLine]) -> JournalEntry:
        # BUG: no balance check, no currency validation, no duplicate guard
        je = JournalEntry(entry_id, entry_date, description, tuple(lines))
        self._entries.append(je)
        return je

    def reverse(self, entry_id: str, reversal_id: str, reversal_date: date, description: str | None = None) -> JournalEntry:
        raise NotImplementedError("reverse not implemented")

    def entries(self) -> tuple[JournalEntry, ...]:
        return tuple(self._entries)
