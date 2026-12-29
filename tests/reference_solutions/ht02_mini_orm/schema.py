"""Reference implementation: SQLite schema definitions for mini-ORM."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_VALID_TYPES = frozenset({"INTEGER", "TEXT", "REAL", "BLOB"})
_VALID_ON_DELETE = frozenset({"RESTRICT", "CASCADE", "SET NULL", "NO ACTION"})


def validate_identifier(name: str) -> str:
    if not isinstance(name, str) or not _IDENT_RE.match(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return name


def _format_default(val: Any) -> str:
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        escaped = val.replace("'", "''")
        return f"'{escaped}'"
    raise ValueError(f"Unsupported default literal type: {type(val).__name__}")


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

    def __post_init__(self) -> None:
        validate_identifier(self.name)
        norm_type = str(self.col_type).upper()
        if norm_type not in _VALID_TYPES:
            raise ValueError(f"Invalid column type: {self.col_type!r}")
        object.__setattr__(self, "col_type", norm_type)

        norm_od = str(self.on_delete).upper()
        if norm_od not in _VALID_ON_DELETE:
            raise ValueError(f"Invalid on_delete action: {self.on_delete!r}")
        object.__setattr__(self, "on_delete", norm_od)

        if self.references is not None:
            if not isinstance(self.references, tuple) or len(self.references) != 2:
                raise ValueError("references must be a (table, column) tuple")
            validate_identifier(self.references[0])
            validate_identifier(self.references[1])


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    unique_constraints: tuple[tuple[str, ...], ...] = ()

    def __post_init__(self) -> None:
        validate_identifier(self.name)
        cols_tuple = tuple(self.columns)
        if not cols_tuple:
            raise ValueError("Table must define at least one column")
        object.__setattr__(self, "columns", cols_tuple)

        col_names = [c.name for c in cols_tuple]
        if len(set(col_names)) != len(col_names):
            raise ValueError(f"Duplicate column names in table {self.name!r}")
        col_set = set(col_names)

        uc_norm = tuple(tuple(validate_identifier(c) for c in grp) for grp in self.unique_constraints)
        for grp in uc_norm:
            if not grp:
                raise ValueError("Empty unique constraint")
            for cname in grp:
                if cname not in col_set:
                    raise ValueError(f"Unique constraint column {cname!r} not in table {self.name!r}")
        object.__setattr__(self, "unique_constraints", uc_norm)

    def column_names(self) -> frozenset[str]:
        return frozenset(c.name for c in self.columns)

    def create_sql(self) -> str:
        parts: list[str] = []
        fks: list[str] = []
        for col in self.columns:
            tokens = [col.name, col.col_type]
            if col.primary_key:
                tokens.append("PRIMARY KEY")
            if not col.nullable and not col.primary_key:
                tokens.append("NOT NULL")
            if col.unique:
                tokens.append("UNIQUE")
            if col.default is not None:
                tokens.append(f"DEFAULT {_format_default(col.default)}")
            parts.append(" ".join(tokens))
            if col.references is not None:
                tgt_table, tgt_col = col.references
                fks.append(
                    f"FOREIGN KEY ({col.name}) REFERENCES {tgt_table}({tgt_col}) ON DELETE {col.on_delete}"
                )
        for grp in self.unique_constraints:
            parts.append(f"UNIQUE ({', '.join(grp)})")
        parts.extend(fks)
        return f"CREATE TABLE IF NOT EXISTS {self.name} ({', '.join(parts)})"
