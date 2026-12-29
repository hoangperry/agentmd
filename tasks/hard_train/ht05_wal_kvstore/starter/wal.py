"""WAL framing and replay (incomplete starter)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class WalCorruptionError(ValueError):
    pass


def encode_record(op: str, key: str, value: str | None, seq: int) -> bytes:
    # BUG: no CRC32 or binary framing
    return (json.dumps({"op": op, "key": key, "value": value, "seq": seq}) + "\n").encode("utf-8")


def append_record(wal_path: Path, op: str, key: str, value: str | None, seq: int) -> int:
    data = encode_record(op, key, value, seq)
    with Path(wal_path).open("ab") as fh:
        fh.write(data)
    return len(data)


def replay_wal(wal_path: Path, *, recover_tail: bool = True) -> tuple[list[dict[str, Any]], int]:
    p = Path(wal_path)
    if not p.is_file():
        return [], 0
    recs = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return recs, p.stat().st_size


def truncate_wal(wal_path: Path, valid_offset: int) -> None:
    pass
