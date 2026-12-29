"""SQLite session and transaction manager (incomplete starter)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from query import Query
from schema import Table


class Session:
    def __init__(self, db_path: str | Path) -> None:
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row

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
        cols = list(data.keys())
        placeholders = ", ".join("?" for _ in cols)
        sql = f"INSERT INTO {table.name} ({', '.join(cols)}) VALUES ({placeholders})"
        cur = self.conn.execute(sql, [data[c] for c in cols])
        return int(cur.lastrowid)

    def fetch_all(self, query: Query) -> list[dict[str, Any]]:
        sql, params = query.build()
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    @contextmanager
    def transaction(self) -> Iterator[None]:
        # BUG: no nested SAVEPOINT support
        try:
            yield
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
