"""Line-based diff3 alignment (incomplete starter)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class MergeChunk:
    kind: str
    lines: tuple[str, ...]
    ours: tuple[str, ...] = ()
    theirs: tuple[str, ...] = ()
    base: tuple[str, ...] = ()


def compute_lcs_ops(base_lines: Sequence[str], target_lines: Sequence[str]) -> list[tuple[str, int, int, int, int]]:
    raise NotImplementedError("compute_lcs_ops not implemented")


def diff3_chunks(
    base_lines: Sequence[str],
    ours_lines: Sequence[str],
    theirs_lines: Sequence[str],
) -> list[MergeChunk]:
    # BUG: always picks ours without merging theirs
    return [MergeChunk("ok", tuple(ours_lines))]
