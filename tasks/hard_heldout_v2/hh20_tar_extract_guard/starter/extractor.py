"""Safe tar/PAX archive extractor (starter stub)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def safe_extract_tar(
    tar_path: Path,
    dest_dir: Path,
    *,
    max_files: int = 500,
    max_total_bytes: int = 10_000_000,
    max_file_bytes: int = 5_000_000,
    allow_internal_symlinks: bool = False,
) -> dict[str, Any]:
    raise NotImplementedError("safe_extract_tar not implemented")
