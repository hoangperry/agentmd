"""Reference implementation: SQLite session with nested SAVEPOINT transactions."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from query import Query
from schema import Table, validate_identifier


class Session:
    def __init__(self, db_path: str | Path) -> None:
        self.conn = sqlite3.connect(str(db_path), isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._tx_depth = 0
        self._sp_counter = 0

    def __enter__(self) -> Session:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    def create_tables(self, tables: Sequence[Table]) -> None:
        for tbl in tables:
            self.conn.execute(tbl.create_sql())

    def insert(self, table: Table, data: dict[str, Any]) -> int:
        if not data:
            raise ValueError("insert data must be non-empty")
        valid_cols = table.column_names()
        cols: list[str] = []
        values: list[Any] = []
        for k, v in data.items():
            cname = validate_identifier(k)
            if cname not in valid_cols:
                raise ValueError(f"Unknown column {cname!r} for table {table.name!r}")
            cols.append(cname)
            values.append(v)
        placeholders = ", ".join("?" for _ in cols)
        sql = f"INSERT INTO {table.name} ({', '.join(cols)}) VALUES ({placeholders})"
        cur = self.conn.execute(sql, values)
        return int(cur.lastrowid)

    def fetch_all(self, query: Query) -> list[dict[str, Any]]:
        sql, params = query.build()
        cur = self.conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self._tx_depth == 0:
            self.conn.execute("BEGIN")
            self._tx_depth += 1
            try:
                yield
            except Exception:
                self._tx_depth -= 1
                self.conn.execute("ROLLBACK")
                raise
            else:
                self._tx_depth -= 1
                self.conn.execute("COMMIT")
        else:
            self._sp_counter += 1
            sp_name = f"sp_{self._sp_counter}"
            self.conn.execute(f"SAVEPOINT {sp_name}")
            self._tx_depth += 1
            try:
                yield
            except Exception:
                self._tx_depth -= 1
                self.conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                self.conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                raise
            else:
                self._tx_depth -= 1
                self.conn.execute(f"RELEASE SAVEPOINT {sp_name}")
