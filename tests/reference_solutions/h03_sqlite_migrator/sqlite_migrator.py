"""Reference solution for h03_sqlite_migrator."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

_MIGRATION_RE = re.compile(r"^(\d+)_(.+)\.sql$")


def _split_sql_statements(sql_text: str) -> list[str]:
    statements: list[str] = []
    buf = ""
    for line in sql_text.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            stmt = buf.strip()
            if stmt:
                statements.append(stmt)
            buf = ""
    if buf.strip():
        statements.append(buf.strip())
    return statements


def _discover_migrations(migrations_dir: Path) -> list[tuple[int, str, str, Path]]:
    if not migrations_dir.is_dir():
        raise ValueError(f"Migrations directory does not exist: {migrations_dir}")
    discovered: list[tuple[int, str, str, Path]] = []
    seen_nums: set[int] = set()
    for path in sorted(migrations_dir.iterdir()):
        if not path.is_file() or path.suffix != ".sql":
            continue
        m = _MIGRATION_RE.match(path.name)
        if not m:
            continue
        ver_str, name = m.group(1), m.group(2)
        ver_num = int(ver_str)
        if ver_num in seen_nums:
            raise ValueError(f"Duplicate migration numeric version: {ver_num}")
        seen_nums.add(ver_num)
        discovered.append((ver_num, ver_str, name, path))
    discovered.sort(key=lambda item: item[0])
    return discovered


def apply_migrations(db_path: str | Path, migrations_dir: str | Path) -> list[str]:
    migrations = _discover_migrations(Path(migrations_dir))
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )

        existing = {
            row[0]: row[1]
            for row in conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
        }

        applied: list[str] = []
        for _, ver_str, name, sql_path in migrations:
            sql_text = sql_path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql_text.encode("utf-8")).hexdigest()

            if ver_str in existing:
                if existing[ver_str] != checksum:
                    raise ValueError(
                        f"Checksum mismatch for already-applied migration {ver_str} ({sql_path.name})"
                    )
                continue

            statements = _split_sql_statements(sql_text)
            applied_at = datetime.now(timezone.utc).isoformat()

            conn.execute("BEGIN")
            try:
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                    (ver_str, name, checksum, applied_at),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

            applied.append(ver_str)

        return applied
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2:
        print("Usage: sqlite_migrator.py <db_path> <migrations_dir>", file=sys.stderr)
        return 1
    try:
        applied = apply_migrations(args[0], args[1])
        print(json.dumps({"applied": applied}))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
