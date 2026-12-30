"""Snapshot backup, verify, restore, and prune operations (starter stub)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def create_snapshot(
    repo_dir: Path,
    source_dir: Path,
    snap_id: str,
    *,
    chunk_size: int = 4096,
) -> dict[str, Any]:
    raise NotImplementedError("create_snapshot not implemented")


def verify_snapshot(repo_dir: Path, snap_id: str) -> dict[str, Any]:
    raise NotImplementedError("verify_snapshot not implemented")


def restore_snapshot(repo_dir: Path, snap_id: str, target_dir: Path) -> dict[str, Any]:
    raise NotImplementedError("restore_snapshot not implemented")


def delete_snapshot(repo_dir: Path, snap_id: str) -> bool:
    raise NotImplementedError("delete_snapshot not implemented")


def prune_orphans(repo_dir: Path) -> dict[str, Any]:
    raise NotImplementedError("prune_orphans not implemented")
