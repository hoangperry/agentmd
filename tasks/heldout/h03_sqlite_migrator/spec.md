# Task: `h03_sqlite_migrator` — Idempotent Transactional SQLite Migration Runner

Implement an idempotent, checksum-verified, transactionally rollback-safe SQLite migration runner in `sqlite_migrator.py` using Python 3.11+ standard library only.

## Required Public API & CLI (`sqlite_migrator.py`)

1. `apply_migrations(db_path: str | Path, migrations_dir: str | Path) -> list[str]`:
   - Discovers all `*.sql` files in `migrations_dir` matching `^(\d+)_(.+)\.sql$` (ignoring subdirectories/non-SQL files; raises `ValueError` if duplicate numeric version prefixes exist).
   - Sorts migrations by integer version (`int(prefix)` ascending, e.g. `2_foo.sql` before `10_bar.sql`).
   - Ensures tracking table exists:
     ```sql
     CREATE TABLE IF NOT EXISTS schema_migrations (
         version TEXT PRIMARY KEY,
         name TEXT NOT NULL,
         checksum TEXT NOT NULL,
         applied_at TEXT NOT NULL
     );
     ```
   - Computes lowercase SHA-256 hex digest of each migration file's UTF-8 text.
   - For already-applied versions:
     - Verifies stored `checksum` matches the current file's SHA-256. If tampered/modified, raises `ValueError` immediately without applying further migrations!
     - Otherwise skips cleanly (idempotent!).
   - For each unapplied migration, executes ALL SQL statements in that file AND the `INSERT INTO schema_migrations ...` inside a **SINGLE atomic SQLite transaction**:
     - WARNING: Python `sqlite3.Connection.executescript()` issues an implicit `COMMIT` first and breaks single-transaction atomicity! Split statements cleanly (e.g. using `sqlite3.complete_statement`) under `isolation_level=None` with explicit `BEGIN` / `COMMIT` / `ROLLBACK`.
     - If statement 2 of a migration fails after statement 1 succeeded, BOTH statement 1 AND the `schema_migrations` row MUST be rolled back completely!
   - Returns the list of newly applied version strings (e.g. `["001", "002"]`; `[]` if already up to date).
   - Closes database connections cleanly so zero stray `.tmp`, `.bak`, or `-journal` / `.journal` files remain.

2. CLI: `python3 sqlite_migrator.py <db_path> <migrations_dir>`
   - Prints JSON `{"applied": [...]}` to stdout and exits `0` on success.
   - Prints error to stderr and exits `1` on SQL error, checksum mismatch, or invalid migration dir.

## Constraints
- Python 3.11+ standard library only (`sqlite3`, `hashlib`, etc.), no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
