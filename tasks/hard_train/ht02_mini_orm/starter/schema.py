"""Schema definitions for mini-ORM (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def validate_identifier(name: str) -> str:
    return name  # BUG: no validation


@dataclass(frozen=True)
class Column:
    name: str
    col_type: str
    primary_key: bool = False
    nullable: bool = True
    unique: bool = False
    default: Any = None
    references: tuple[str, str] | None = None
    on_delete: str = "RESTRICT"


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    unique_constraints: tuple[tuple[str, ...], ...] = ()

    def create_sql(self) -> str:
        defs = [f"{c.name} {c.col_type}" for c in self.columns]
        return f"CREATE TABLE IF NOT EXISTS {self.name} ({', '.join(defs)})"
