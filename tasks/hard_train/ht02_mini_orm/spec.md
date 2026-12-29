# Task: `ht02_mini_orm` — SQLite Mini-ORM with Savepoints & Migrations

Implement a 4-file SQLite mini-ORM (`schema.py`, `query.py`, `session.py`, `migrations.py`) using Python 3.11+ standard library only (`sqlite3`, `hashlib`, etc.).

## Required Module APIs

### 1. `schema.py`
- `validate_identifier(name: str) -> str`: allow only `^[A-Za-z_][A-Za-z0-9_]*$`; raise `ValueError` otherwise.
- `@dataclass(frozen=True) class Column`:
  - `name: str`
  - `col_type: str` (one of `"INTEGER"`, `"TEXT"`, `"REAL"`, `"BLOB"`, case-insensitive -> normalized uppercase; raise `ValueError` otherwise)
  - `primary_key: bool = False`
  - `nullable: bool = True`
  - `unique: bool = False`
  - `default: Any = None`
  - `references: tuple[str, str] | None = None` (`(target_table, target_column)`)
  - `on_delete: str = "RESTRICT"` (one of `"RESTRICT"`, `"CASCADE"`, `"SET NULL"`, `"NO ACTION"`)
- `@dataclass(frozen=True) class Table`:
  - `name: str`
  - `columns: tuple[Column, ...]` (accepts `list[Column]` or `tuple[Column, ...]` in `__init__` / `__post_init__`)
  - `unique_constraints: tuple[tuple[str, ...], ...] = ()` (composite unique constraints; validate every referenced column exists in `columns`)
  - `create_sql() -> str`: produce valid SQLite `CREATE TABLE IF NOT EXISTS <name> (...)` including `PRIMARY KEY`, `NOT NULL`, `UNIQUE`, composite `UNIQUE (c1, c2)`, and `FOREIGN KEY (col) REFERENCES target(col) ON DELETE <action>`.

### 2. `query.py`
- `class Query`:
  - `Query(table: Table, alias: str | None = None)` — immutable/copy-on-write chainable builder!
  - `.select(*cols: str) -> Query`: accepts `"col"`, `"alias.col"`, or `"alias.col AS out_name"`; validate every identifier token against SQL injection (`ValueError`). Defaults to `"*"` if not called.
  - `.join(other: Table, on: tuple[str, str], *, alias: str | None = None, kind: str = "INNER") -> Query`: supports `"INNER"` and `"LEFT"`; `on=(left_expr, right_expr)` where each is `"col"` or `"alias.col"` (validated identifiers).
  - `.where(column: str, op: str, value: Any = None) -> Query`:
    - Allowed operators (case-insensitive): `"="`, `"!="`, `"<"`, `"<="`, `">"`, `">="`, `"LIKE"`, `"IS NULL"`, `"IS NOT NULL"`, `"IN"`, `"NOT IN"`. Reject any other operator with `ValueError`.
    - ALL values MUST be parameterized using `?` placeholders (never interpolated into SQL!).
    - Empty `"IN"` (`value == []` or empty sequence) MUST compile to `1 = 0` with zero params so executing it returns `[]` cleanly without SQL syntax error!
    - Empty `"NOT IN"` (`value == []`) MUST compile to `1 = 1` with zero params!
  - `.order_by(column: str, desc: bool = False) -> Query`
  - `.limit(n: int) -> Query` (must be `>= 0` int, not bool)
  - `.offset(n: int) -> Query` (must be `>= 0` int, not bool)
  - `.build() -> tuple[str, list[Any]]`: return `(sql, params)`.

### 3. `session.py`
- `class Session`:
  - `Session(db_path: str | Path)`: opens SQLite connection with `isolation_level=None` (explicit transaction management), `row_factory=sqlite3.Row`, and executes `PRAGMA foreign_keys = ON`. Supports context manager (`__enter__` / `__exit__`) and `.close()`.
  - `create_tables(tables: Sequence[Table]) -> None`
  - `insert(table: Table, data: dict[str, Any]) -> int`: validates column names belong to `table`, executes parameterized `INSERT`, returns `lastrowid`.
  - `fetch_all(query: Query) -> list[dict[str, Any]]`: executes `query.build()` and returns list of `dict(row)`.
  - `transaction()` context manager:
    - If not currently in a transaction: executes `BEGIN`, commits on normal exit, `ROLLBACK` on exception (re-raising the exception).
    - If nested inside an active transaction: creates `SAVEPOINT sp_<depth>`, executes `RELEASE SAVEPOINT sp_<depth>` on normal exit, or `ROLLBACK TO SAVEPOINT sp_<depth>` followed by `RELEASE SAVEPOINT sp_<depth>` on exception (re-raising the exception) so the **outer transaction remains intact** and can still commit!

### 4. `migrations.py`
- `class ChecksumDriftError(ValueError): pass`
- `@dataclass(frozen=True) class Migration`:
  - `version: int` (positive integer)
  - `name: str` (non-empty)
  - `sql: str` (non-empty DDL/DML statement(s))
  - `@property def checksum(self) -> str`: lowercase hex SHA-256 of `self.sql.strip().encode("utf-8")`.
- `class MigrationRunner`:
  - `MigrationRunner(session: Session)`
  - Ensures `_schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL, applied_at TEXT NOT NULL)` exists.
  - `applied_versions() -> list[int]`: sorted list of applied integer versions.
  - `apply(migrations: Sequence[Migration]) -> list[int]`:
    - Validate no duplicate versions (`ValueError`).
    - Sort migrations by `version` ascending.
    - Check all already-applied versions FIRST: if any applied migration is missing from the passed list with a differing checksum, or has `stored_checksum != mig.checksum`, raise `ChecksumDriftError` WITHOUT applying any new migration!
    - Apply each pending migration inside `session.transaction()`, recording its `(version, name, checksum, applied_at)`. If any migration fails, roll back that migration cleanly and re-raise.
    - Idempotent: re-running with the same migrations returns `[]`.
    - Return sorted list of newly applied version ints.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
