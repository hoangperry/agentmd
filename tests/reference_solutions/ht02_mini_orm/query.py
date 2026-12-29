"""Reference implementation: immutable parameterized SQL query builder."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from schema import Table, validate_identifier

_VALID_OPS = frozenset({"=", "!=", "<", "<=", ">", ">=", "LIKE", "IS NULL", "IS NOT NULL", "IN", "NOT IN"})
_VALID_JOIN_KINDS = frozenset({"INNER", "LEFT"})
_AS_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)\s+[Aa][Ss]\s+([A-Za-z_][A-Za-z0-9_]*)\s*$")


def _validate_col_ref(expr: str) -> str:
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError(f"Invalid column reference: {expr!r}")
    s = expr.strip()
    if "." in s:
        parts = s.split(".")
        if len(parts) != 2:
            raise ValueError(f"Invalid qualified column reference: {expr!r}")
        return f"{validate_identifier(parts[0])}.{validate_identifier(parts[1])}"
    return validate_identifier(s)


def _validate_select_expr(expr: str) -> str:
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError(f"Invalid select expression: {expr!r}")
    s = expr.strip()
    if s == "*":
        return "*"
    m = _AS_RE.match(s)
    if m:
        col_part = _validate_col_ref(m.group(1))
        alias_part = validate_identifier(m.group(2))
        return f"{col_part} AS {alias_part}"
    return _validate_col_ref(s)


class Query:
    def __init__(
        self,
        table: Table,
        alias: str | None = None,
        *,
        _select: tuple[str, ...] = (),
        _joins: tuple[tuple[str, Table, str | None, tuple[str, str]], ...] = (),
        _where: tuple[tuple[str, str, Any], ...] = (),
        _order_by: tuple[tuple[str, bool], ...] = (),
        _limit: int | None = None,
        _offset: int | None = None,
    ) -> None:
        self.table = table
        self.alias = validate_identifier(alias) if alias is not None else None
        self._select = _select
        self._joins = _joins
        self._where = _where
        self._order_by = _order_by
        self._limit = _limit
        self._offset = _offset

    def _clone(self, **overrides: Any) -> Query:
        return Query(
            self.table,
            self.alias,
            _select=overrides.get("_select", self._select),
            _joins=overrides.get("_joins", self._joins),
            _where=overrides.get("_where", self._where),
            _order_by=overrides.get("_order_by", self._order_by),
            _limit=overrides.get("_limit", self._limit),
            _offset=overrides.get("_offset", self._offset),
        )

    def select(self, *cols: str) -> Query:
        validated = tuple(_validate_select_expr(c) for c in cols)
        return self._clone(_select=validated)

    def join(
        self,
        other: Table,
        on: tuple[str, str],
        *,
        alias: str | None = None,
        kind: str = "INNER",
    ) -> Query:
        norm_kind = str(kind).upper()
        if norm_kind not in _VALID_JOIN_KINDS:
            raise ValueError(f"Invalid join kind: {kind!r}")
        if not isinstance(on, tuple) or len(on) != 2:
            raise ValueError("join 'on' must be a 2-tuple of column expressions")
        left_ref = _validate_col_ref(on[0])
        right_ref = _validate_col_ref(on[1])
        norm_alias = validate_identifier(alias) if alias is not None else None
        return self._clone(_joins=(*self._joins, (norm_kind, other, norm_alias, (left_ref, right_ref))))

    def where(self, column: str, op: str, value: Any = None) -> Query:
        col_ref = _validate_col_ref(column)
        norm_op = " ".join(str(op).upper().split())
        if norm_op not in _VALID_OPS:
            raise ValueError(f"Disallowed WHERE operator: {op!r}")
        if norm_op in {"IN", "NOT IN"}:
            if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
                raise ValueError(f"{norm_op} value must be a non-string sequence")
            value = tuple(value)
        return self._clone(_where=(*self._where, (col_ref, norm_op, value)))

    def order_by(self, column: str, desc: bool = False) -> Query:
        col_ref = _validate_col_ref(column)
        return self._clone(_order_by=(*self._order_by, (col_ref, bool(desc))))

    def limit(self, n: int) -> Query:
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError(f"limit must be a non-negative integer, got {n!r}")
        return self._clone(_limit=n)

    def offset(self, n: int) -> Query:
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError(f"offset must be a non-negative integer, got {n!r}")
        return self._clone(_offset=n)

    def build(self) -> tuple[str, list[Any]]:
        select_sql = ", ".join(self._select) if self._select else "*"
        from_sql = f"{self.table.name} AS {self.alias}" if self.alias else self.table.name
        parts = [f"SELECT {select_sql} FROM {from_sql}"]
        params: list[Any] = []

        for kind, other, j_alias, (left_ref, right_ref) in self._joins:
            target = f"{other.name} AS {j_alias}" if j_alias else other.name
            parts.append(f"{kind} JOIN {target} ON {left_ref} = {right_ref}")

        if self._where:
            clauses: list[str] = []
            for col_ref, op, val in self._where:
                if op in {"IS NULL", "IS NOT NULL"}:
                    clauses.append(f"{col_ref} {op}")
                elif op == "IN":
                    if len(val) == 0:
                        clauses.append("1 = 0")
                    else:
                        placeholders = ", ".join("?" for _ in val)
                        clauses.append(f"{col_ref} IN ({placeholders})")
                        params.extend(val)
                elif op == "NOT IN":
                    if len(val) == 0:
                        clauses.append("1 = 1")
                    else:
                        placeholders = ", ".join("?" for _ in val)
                        clauses.append(f"{col_ref} NOT IN ({placeholders})")
                        params.extend(val)
                else:
                    clauses.append(f"{col_ref} {op} ?")
                    params.append(val)
            parts.append("WHERE " + " AND ".join(clauses))

        if self._order_by:
            ob = [f"{col} {'DESC' if is_desc else 'ASC'}" for col, is_desc in self._order_by]
            parts.append("ORDER BY " + ", ".join(ob))

        if self._limit is not None:
            parts.append("LIMIT ?")
            params.append(self._limit)
        elif self._offset is not None:
            parts.append("LIMIT -1")

        if self._offset is not None:
            parts.append("OFFSET ?")
            params.append(self._offset)

        return " ".join(parts), params
