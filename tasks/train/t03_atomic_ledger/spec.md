# Task: `t03_atomic_ledger` — Atomic Checksummed Ledger CLI

Implement an atomic, checksum-verified JSONL ledger CLI in `ledger.py` using Python 3.11+ standard library only.

## Ledger File Format
Each line in the ledger file is a compact JSON object with fields:
- `id`: non-empty string (unique across the entire ledger)
- `account`: non-empty string
- `amount_cents`: integer (MUST NOT be `bool` or `float`)
- `sha256`: lowercase hex SHA-256 of UTF-8 string `f"{id}|{account}|{amount_cents}"`

## Required CLI Interface (`python3 ledger.py ...`)

1. `python3 ledger.py append <ledger_path> --row '<json_object>'`
   or `python3 ledger.py append <ledger_path> --batch <json_array_file>`
   - If `<ledger_path>` already exists, validate all existing rows AND their `sha256` checksums first. If the existing file is corrupted or tampered, abort with exit code `1` without modifying it.
   - Validate every new row (`id` non-empty str, `account` non-empty str, `amount_cents` strict `int` and `not isinstance(v, bool)`).
   - Reject duplicate `id` (either already in the existing ledger or duplicated within the same batch).
   - Compute `sha256` for each new row.
   - Write the full updated ledger **atomically** (write to a temporary file in the same directory, flush + `fsync`, then `os.replace(tmp_path, ledger_path)`).
   - On ANY error during validation or writing, roll back completely: the original `<ledger_path>` MUST remain byte-identical (or remain absent if it did not exist), and ZERO `.tmp`, `.bak`, `.journal`, or `.orig` files may remain!
   - Exit `0` on success, `1` on any error.

2. `python3 ledger.py summary <ledger_path>`
   - Reads and verifies every line's JSON syntax, required fields, unique `id`, and `sha256` checksum.
   - If valid, prints a single JSON object to stdout:
     `{"count": <int>, "total_cents": <int>, "by_account": {"<account>": <int>, ...}}`
     and exits `0`.
   - If missing, empty-line corrupted, duplicate ID, or checksum mismatch, prints an error to stderr and exits `1`.

## Constraints
- Python 3.11+ standard library only.
- Leave ZERO `.tmp`, `.bak`, `.journal`, or `.orig` files in the workspace or target directory.
