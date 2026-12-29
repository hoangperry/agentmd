# Task: `ht05_wal_kvstore` — Crash-Safe Write-Ahead-Log KV Store

Implement a 3-file crash-safe WAL key-value store (`wal.py`, `compactor.py`, `store.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Binary Framed WAL Format
Each record in `kv.wal` is framed as:
- 8-byte big-endian header: `struct.pack(">II", crc32, payload_len)`
  - `payload`: compact UTF-8 JSON bytes `{"op": "PUT"|"DEL", "key": <str>, "value": <str|None>, "seq": <int>}`
  - `crc32`: `zlib.crc32(payload) & 0xFFFFFFFF`
  - `payload_len`: `len(payload)`
- Followed immediately by `payload` bytes.

## Required Module APIs

### 1. `wal.py`
- `class WalCorruptionError(ValueError): pass`
- `encode_record(op: str, key: str, value: str | None, seq: int) -> bytes`:
  - Validate `op in {"PUT", "DEL"}`, `key` non-empty `str`, `value` is `str` when `op == "PUT"` (else `ValueError`), `seq >= 1` strict `int`.
  - Return framed bytes (`8-byte header + payload`).
- `append_record(wal_path: Path, op: str, key: str, value: str | None, seq: int) -> int`:
  - Append framed record to `wal_path`, flush + `os.fsync()`, return byte length written.
- `replay_wal(wal_path: Path, *, recover_tail: bool = True) -> tuple[list[dict[str, Any]], int]`:
  - Read records sequentially from `wal_path` (if file does not exist, return `([], 0)`).
  - Verify header completeness, payload completeness, CRC32 checksum, and JSON schema for every frame.
  - If `recover_tail=True`: on a truncated header/payload OR CRC32 mismatch at the tail, stop cleanly at the last valid record boundary and return `(valid_records, valid_byte_offset)`.
  - If `recover_tail=False`: raise `WalCorruptionError` on ANY truncated frame, CRC32 mismatch, or malformed payload.
- `truncate_wal(wal_path: Path, valid_offset: int) -> None`:
  - Truncate `wal_path` cleanly to `valid_offset` bytes and `os.fsync()`.

### 2. `compactor.py`
- `compact_wal(wal_path: Path, live_items: dict[str, str], tombstones: set[str], start_seq: int = 1) -> int`:
  - Write a fresh compacted WAL into a temporary file in `wal_path.parent` containing:
    1. All `PUT` records for `sorted(live_items.items())`, assigning sequential `seq` starting at `start_seq`.
    2. All `DEL` tombstone records for `sorted(tombstones - set(live_items.keys()))`, continuing sequential `seq`.
  - Flush + `os.fsync()` the temporary file, then atomically replace `wal_path` with `os.replace(tmp_path, wal_path)`.
  - Clean up any temporary file on failure so ZERO stray `.tmp`, `.compact`, `.journal`, `.bak`, or `.orig` files ever remain!
  - Return the highest `seq` written (or `start_seq - 1` if empty).

### 3. `store.py`
- `class KVStore`:
  - `KVStore(data_dir: Path)`:
    - Stores WAL at `Path(data_dir) / "kv.wal"`.
    - Replays WAL with `recover_tail=True`. If `wal_path` had trailing garbage/partial bytes (`file_size > valid_offset`), immediately calls `truncate_wal(wal_path, valid_offset)` so subsequent appends remain clean!
    - Reconstructs in-memory live dict, tombstone set (keys whose latest record is `DEL`), and `last_seq`.
  - `put(key: str, value: str) -> int`: validate `key` non-empty `str` and `value` is `str`, append `PUT` record, update memory, remove `key` from tombstones, return new `seq`.
  - `delete(key: str) -> bool`: if `key` is currently live, append `DEL` record, remove from live dict, add to tombstones, return `True`; if not live, return `False` without writing a redundant record.
  - `get(key: str, default: str | None = None) -> str | None`
  - `keys() -> list[str]`: sorted list of live keys.
  - `tombstones() -> set[str]`: copy of tombstone key set.
  - `compact(*, keep_tombstones: bool = True) -> int`: atomically compact `kv.wal` using `compact_wal`, preserving latest values and (when `keep_tombstones=True`) tombstones, updating `last_seq`, and returning number of records in the compacted WAL.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Zero stray `.tmp`, `.compact`, `.bak`, `.journal`, or `.orig` files in data_dir or workspace.
