"""Parameterized query builder (incomplete starter)."""

from __future__ import annotations

from typing import Any

from schema import Table


class Query:
    def __init__(self, table: Table, alias: str | None = None) -> None:
        self.table = table
        self.alias = alias
        self._select: list[str] = []
        self._where: list[tuple[str, str, Any]] = []

    def select(self, *cols: str) -> Query:
        self._select = list(cols)
        return self

    def join(self, other: Table, on: tuple[str, str], *, alias: str | None = None, kind: str = "INNER") -> Query:
        raise NotImplementedError("join not implemented")

    def where(self, column: str, op: str, value: Any = None) -> Query:
        self._where.append((column, op, value))
        return self

    def order_by(self, column: str, desc: bool = False) -> Query:
        raise NotImplementedError("order_by not implemented")

    def limit(self, n: int) -> Query:
        raise NotImplementedError("limit not implemented")

    def offset(self, n: int) -> Query:
        raise NotImplementedError("offset not implemented")

    def build(self) -> tuple[str, list[Any]]:
        cols = ", ".join(self._select) if self._select else "*"
        sql = f"SELECT {cols} FROM {self.table.name}"
        params: list[Any] = []
        if self._where:
            clauses = []
            for col, op, val in self._where:
                clauses.append(f"{col} {op} ?")
                params.append(val)
            sql += " WHERE " + " AND ".join(clauses)
        return sql, params
