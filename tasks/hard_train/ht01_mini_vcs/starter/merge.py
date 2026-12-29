"""3-way merge engine (incomplete starter)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def find_merge_base(repo_root: Path, oid_a: str, oid_b: str) -> str | None:
    raise NotImplementedError("find_merge_base not implemented")


def merge_lines_3way(
    base: str,
    ours: str,
    theirs: str,
    ours_label: str = "HEAD",
    theirs_label: str = "MERGE_HEAD",
) -> tuple[str, bool]:
    raise NotImplementedError("merge_lines_3way not implemented")


def merge_branch(repo_root: Path, branch_name: str) -> dict[str, Any]:
    raise NotImplementedError("merge_branch not implemented")
