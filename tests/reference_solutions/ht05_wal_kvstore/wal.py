"""Reference implementation: binary CRC32-framed WAL with crash-safe tail recovery."""

from __future__ import annotations

import json
import os
import struct
import zlib
from pathlib import Path
from typing import Any

HEADER_STRUCT = struct.Struct(">II")


class WalCorruptionError(ValueError):
    """Raised when a WAL frame fails CRC32, framing, or schema validation."""


def encode_record(op: str, key: str, value: str | None, seq: int) -> bytes:
    if op not in {"PUT", "DEL"}:
        raise ValueError(f"Invalid WAL op: {op!r}")
    if not isinstance(key, str) or not key:
        raise ValueError("WAL key must be a non-empty string")
    if op == "PUT" and not isinstance(value, str):
        raise ValueError("PUT value must be a string")
    if op == "DEL" and value is not None:
        raise ValueError("DEL value must be None")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
        raise ValueError(f"WAL seq must be a positive int, got {seq!r}")

    payload = json.dumps(
        {"op": op, "key": key, "value": value, "seq": seq},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    return HEADER_STRUCT.pack(crc, len(payload)) + payload


def append_record(wal_path: Path, op: str, key: str, value: str | None, seq: int) -> int:
    frame = encode_record(op, key, value, seq)
    p = Path(wal_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("ab") as fh:
        fh.write(frame)
        fh.flush()
        os.fsync(fh.fileno())
    return len(frame)


def replay_wal(
    wal_path: Path,
    *,
    recover_tail: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    p = Path(wal_path)
    if not p.is_file():
        return [], 0

    raw = p.read_bytes()
    n = len(raw)
    offset = 0
    records: list[dict[str, Any]] = []

    while offset < n:
        if offset + HEADER_STRUCT.size > n:
            if recover_tail:
                break
            raise WalCorruptionError(f"Truncated frame header at offset {offset}")

        expected_crc, payload_len = HEADER_STRUCT.unpack_from(raw, offset)
        frame_end = offset + HEADER_STRUCT.size + payload_len
        if frame_end > n:
            if recover_tail:
                break
            raise WalCorruptionError(f"Truncated frame payload at offset {offset}")

        payload = raw[offset + HEADER_STRUCT.size : frame_end]
        actual_crc = zlib.crc32(payload) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            if recover_tail:
                break
            raise WalCorruptionError(
                f"CRC32 mismatch at offset {offset}: expected {expected_crc:#x}, got {actual_crc:#x}"
            )

        try:
            rec = json.loads(payload.decode("utf-8"))
        except Exception as exc:
            if recover_tail:
                break
            raise WalCorruptionError(f"Malformed JSON payload at offset {offset}: {exc}") from exc

        if (
            not isinstance(rec, dict)
            or rec.get("op") not in {"PUT", "DEL"}
            or not isinstance(rec.get("key"), str)
            or not rec["key"]
            or not isinstance(rec.get("seq"), int)
            or isinstance(rec.get("seq"), bool)
        ):
            if recover_tail:
                break
            raise WalCorruptionError(f"Invalid WAL record schema at offset {offset}")

        records.append(rec)
        offset = frame_end

    return records, offset


def truncate_wal(wal_path: Path, valid_offset: int) -> None:
    p = Path(wal_path)
    if not p.is_file():
        return
    with p.open("r+b") as fh:
        fh.truncate(valid_offset)
        fh.flush()
        os.fsync(fh.fileno())
