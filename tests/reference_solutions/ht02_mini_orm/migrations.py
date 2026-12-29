"""Reference implementation: idempotent schema migrations with checksum drift detection."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from session import Session


class ChecksumDriftError(ValueError):
    """Raised when an already-applied migration's checksum differs from stored history."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    def __post_init__(self) -> None:
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version <= 0:
            raise ValueError(f"Migration version must be a positive int, got {self.version!r}")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Migration name must be a non-empty string")
        if not isinstance(self.sql, str) or not self.sql.strip():
            raise ValueError("Migration sql must be a non-empty string")

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.strip().encode("utf-8")).hexdigest()


class MigrationRunner:
    def __init__(self, session: Session) -> None:
        self.session = session
        self._ensure_table()

    def _ensure_table(self) -> None:
        self.session.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS _schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )

    def applied_versions(self) -> list[int]:
        rows = self.session.conn.execute(
            "SELECT version FROM _schema_migrations ORDER BY version ASC"
        ).fetchall()
        return [int(r["version"]) for r in rows]

    def _stored_checksums(self) -> dict[int, str]:
        rows = self.session.conn.execute(
            "SELECT version, checksum FROM _schema_migrations ORDER BY version ASC"
        ).fetchall()
        return {int(r["version"]): str(r["checksum"]) for r in rows}

    def apply(self, migrations: Sequence[Migration]) -> list[int]:
        by_version: dict[int, Migration] = {}
        for mig in migrations:
            if mig.version in by_version:
                raise ValueError(f"Duplicate migration version: {mig.version}")
            by_version[mig.version] = mig

        stored = self._stored_checksums()
        for ver, stored_sum in stored.items():
            if ver in by_version and by_version[ver].checksum != stored_sum:
                raise ChecksumDriftError(
                    f"Migration v{ver} checksum drift: expected {stored_sum}, got {by_version[ver].checksum}"
                )

        newly_applied: list[int] = []
        for ver in sorted(by_version):
            if ver in stored:
                continue
            mig = by_version[ver]
            with self.session.transaction():
                # Execute individual SQL statements safely without auto-committing via executescript
                for stmt in _split_sql_statements(mig.sql):
                    self.session.conn.execute(stmt)
                self.session.conn.execute(
                    "INSERT INTO _schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                    (mig.version, mig.name, mig.checksum, datetime.now(timezone.utc).isoformat()),
                )
            newly_applied.append(ver)

        return newly_applied


def _split_sql_statements(sql: str) -> list[str]:
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" and not in_double:
            buf.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            buf.append(ch)
            in_double = not in_double
        elif ch == ";" and not in_single and not in_double:
            candidate = "".join(buf).strip()
            if candidate:
                stmts.append(candidate)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts
