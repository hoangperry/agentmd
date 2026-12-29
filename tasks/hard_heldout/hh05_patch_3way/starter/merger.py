"""3-way text and atomic file merger (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from diff3 import MergeChunk, diff3_chunks


@dataclass(frozen=True)
class MergeResult:
    merged_text: str
    has_conflicts: bool
    conflict_count: int
    chunks: tuple[MergeChunk, ...]


def merge_texts(
    base: str,
    ours: str,
    theirs: str,
    *,
    ours_label: str = "OURS",
    theirs_label: str = "THEIRS",
    strategy: str = "markers",
) -> MergeResult:
    chunks = tuple(diff3_chunks(base.splitlines(keepends=True), ours.splitlines(keepends=True), theirs.splitlines(keepends=True)))
    return MergeResult(ours, False, 0, chunks)


def merge_files(
    base_path: Path,
    ours_path: Path,
    theirs_path: Path,
    out_path: Path,
    *,
    ours_label: str = "OURS",
    theirs_label: str = "THEIRS",
    strategy: str = "markers",
) -> MergeResult:
    raise NotImplementedError("merge_files not implemented")
