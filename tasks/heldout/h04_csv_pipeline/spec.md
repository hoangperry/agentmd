# Task: `h04_csv_pipeline` — RFC 4180 CSV Filter, Dedup & Aggregate CLI

Implement a robust CSV transformation CLI in `csv_pipeline.py` using Python 3.11+ standard library only.

## Required CLI Interface (`python3 csv_pipeline.py ...`)

`python3 csv_pipeline.py <input_csv> <output_csv> [--filter col=val ...] [--dedup-by col] [--sum-by group_col:val_col]`

Processing pipeline runs in exact order:
1. **Read `<input_csv>`:**
   - Decode with UTF-8 BOM tolerance (`encoding="utf-8-sig"`, `newline=""`) using `csv.DictReader` so quoted fields containing commas, escaped quotes (`""`), and **embedded newlines** are parsed intact!
2. **`--filter col=val` (repeatable):**
   - Each `--filter` argument filters rows keeping only those where `row[col] == val` (AND semantics across multiple `--filter` flags).
   - If `col` does not exist in CSV headers (or `=` is missing), exit `1` without writing `<output_csv>`.
3. **`--dedup-by col` (optional):**
   - Deduplicates rows by `row[col]`, keeping the **first** occurrence in original input order (stable).
   - If `col` is not in headers, exit `1`.
4. **`--sum-by group_col:val_col` (optional):**
   - Validates both `group_col` and `val_col` exist in headers.
   - Parses each `row[val_col]` with `decimal.Decimal` (rejecting non-numeric values with exit `1`).
   - Groups by `group_col` and sums exact `Decimal` totals.
   - Formats numeric totals cleanly without trailing floating-point noise (e.g. `Decimal("10.50")` -> `"10.50"` or normalized decimal without scientific notation; specifically strip unnecessary trailing zeros after decimal point only if `.00` -> wait: let's be unambiguous! Format using normalized fixed-point string: if integer value e.g. `10` -> `"10"`, else remove trailing fractional zeros e.g. `"10.50"` -> `"10.5"`, NEVER scientific notation like `1E+2`).
   - Output header is `[group_col, f"sum_{val_col}"]`.
   - Output rows are sorted deterministically by **descending numeric sum**, breaking ties by **ascending `group_col`** (lexicographical)!
   - If `--sum-by` is NOT provided, write the filtered/deduped rows preserving original header order and row order.
5. **Atomic Output Write:**
   - Write `<output_csv>` atomically via temp file in same directory + `os.replace` (`encoding="utf-8"`, `newline=""`).
   - On any error, leave existing `<output_csv>` untouched and leave ZERO `.tmp`, `.bak`, `.journal`, or `.orig` files behind; exit `1`.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
