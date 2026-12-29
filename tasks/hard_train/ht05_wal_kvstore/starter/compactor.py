"""Atomic WAL compactor (incomplete starter)."""

from __future__ import annotations

from pathlib import Path


def compact_wal(
    wal_path: Path,
    live_items: dict[str, str],
    tombstones: set[str],
    start_seq: int = 1,
) -> int:
    raise NotImplementedError("compact_wal not implemented")
