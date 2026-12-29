# Task: `hh03_csv_sql_engine` — Mini SQL Query Engine over CSV Files

Implement a pure-Python SQL query engine over CSV files in `csv_sql.py` using Python 3.11+ standard library only (**DO NOT** import `sqlite3`, and **DO NOT** use `eval()` or `exec()`).

## Required Public API (`csv_sql.py`)
- `execute_sql(query: str, tables: dict[str, Path | str]) -> list[dict[str, Any]]`
  Execute a `SELECT` SQL query against CSV files mapped by table name in `tables`. Raise `ValueError` on ANY malformed SQL, unknown table, unknown/ambiguous column, or invalid clause.

## CSV Loading & Type Coercion
- Each CSV file is UTF-8 with a header row of column names.
- Cell coercion:
  - Empty string `""` or exact `"NULL"` -> `None`
  - Strict base-10 integer (`^-?\d+$`) -> `int`
  - Strict decimal float (`^-?\d+\.\d+$`) -> `float`
  - Otherwise -> `str`

## Required SQL Semantics (case-insensitive keywords)
1. **`SELECT` list**:
   - `*`, `col`, `table_or_alias.col`, arithmetic expressions (`+`, `-`, `*`, `/` with precedence and parentheses), and aggregate functions: `COUNT(*)`, `COUNT(expr)`, `SUM(expr)`, `AVG(expr)`, `MIN(expr)`, `MAX(expr)`.
   - Optional `AS alias` (output dict key is `alias` if given, else column name or normalized expression string).
2. **`FROM` & `JOIN`**:
   - `FROM <table> [AS <alias> | <alias>]`
   - Zero or more `INNER JOIN` or `LEFT [OUTER] JOIN` clauses with `ON <left_col> = <right_col>`.
   - `LEFT JOIN` MUST preserve unmatched left rows with `None` for all right-table columns.
   - Ambiguous unqualified column references across joined tables MUST raise `ValueError`.
3. **`WHERE` clause**:
   - Boolean operator precedence: `(...)` > `NOT` > `AND` > `OR`.
   - Comparisons: `=`, `!=`, `<>`, `<`, `<=`, `>`, `>=` (comparing with `None` yields `False` in `WHERE`).
   - `expr IS NULL`, `expr IS NOT NULL`.
   - `expr [NOT] IN (val1, val2, ...)`.
   - `expr [NOT] LIKE 'pattern'` (`%` matches zero or more chars, `_` matches any single char; case-sensitive).
4. **`GROUP BY` & `HAVING`**:
   - `GROUP BY col1, col2, ...` groups rows by exact tuple of values (`None` values group together).
   - Aggregates ignore `None` values except `COUNT(*)` which counts all rows in the group; `SUM`/`AVG`/`MIN`/`MAX` over zero non-null values return `None`.
   - `HAVING <expr>` filters post-aggregation groups (supports aggregates and grouped columns).
   - Aggregate query without `GROUP BY` produces a single summary row (even over 0 input rows: `COUNT(*) -> 0`, others `-> None`).
5. **`ORDER BY`, `LIMIT`, `OFFSET`**:
   - `ORDER BY expr [ASC | DESC] [NULLS LAST | NULLS FIRST], ...` (default direction `ASC`; default null placement `NULLS LAST` for both `ASC` and `DESC` when unspecified!).
   - `ORDER BY` may reference output aliases from `SELECT` as well as columns/aggregates.
   - `LIMIT <non_neg_int> [OFFSET <non_neg_int>]`.
6. **Strict Validation (`ValueError`)**:
   - Reject missing `FROM`, trailing garbage tokens, unclosed quotes/parentheses, unknown tables/columns, division by zero, negative `LIMIT`/`OFFSET`, or non-`SELECT` statements.

## Constraints
- Python 3.11+ standard library only; DO NOT import `sqlite3`; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
