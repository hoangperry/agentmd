"""Starter implementation for h03_sqlite_migrator (incomplete/buggy)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path


def apply_migrations(db_path: str | Path, migrations_dir: str | Path) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, name TEXT, checksum TEXT, applied_at TEXT)"
    )
    applied: list[str] = []
    for sql_file in sorted(Path(migrations_dir).glob("*.sql")):
        version = sql_file.stem.split("_", 1)[0]
        row = conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone()
        if row:
            continue
        conn.executescript(sql_file.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO schema_migrations VALUES (?, ?, ?, 'now')",
            (version, sql_file.name, "none"),
        )
        conn.commit()
        applied.append(version)
    conn.close()
    return applied


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    res = apply_migrations(args[0], args[1])
    print(json.dumps({"applied": res}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
