"""Reference implementation: 3-way text and atomic file merger."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from diff3 import MergeChunk, diff3_chunks

VALID_STRATEGIES = frozenset({"markers", "ours", "theirs"})


@dataclass(frozen=True)
class MergeResult:
    merged_text: str
    has_conflicts: bool
    conflict_count: int
    chunks: tuple[MergeChunk, ...]


def _ensure_nl(lines: tuple[str, ...]) -> list[str]:
    if not lines:
        return []
    out = list(lines)
    if not out[-1].endswith("\n"):
        out[-1] = out[-1] + "\n"
    return out


def merge_texts(
    base: str,
    ours: str,
    theirs: str,
    *,
    ours_label: str = "OURS",
    theirs_label: str = "THEIRS",
    strategy: str = "markers",
) -> MergeResult:
    if strategy not in VALID_STRATEGIES:
        raise ValueError(f"Invalid merge strategy: {strategy!r}")

    chunks = tuple(
        diff3_chunks(
            base.splitlines(keepends=True),
            ours.splitlines(keepends=True),
            theirs.splitlines(keepends=True),
        )
    )
    out: list[str] = []
    conflict_count = 0

    for ch in chunks:
        if ch.kind == "ok":
            out.extend(ch.lines)
        else:
            conflict_count += 1
            if strategy == "ours":
                out.extend(ch.ours)
            elif strategy == "theirs":
                out.extend(ch.theirs)
            else:
                out.append(f"<<<<<<< {ours_label}\n")
                out.extend(_ensure_nl(ch.ours))
                out.append("=======\n")
                out.extend(_ensure_nl(ch.theirs))
                out.append(f">>>>>>> {theirs_label}\n")

    has_conflicts = (strategy == "markers") and (conflict_count > 0)
    return MergeResult(
        merged_text="".join(out),
        has_conflicts=has_conflicts,
        conflict_count=conflict_count,
        chunks=chunks,
    )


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
    base_txt = Path(base_path).read_text(encoding="utf-8")
    ours_txt = Path(ours_path).read_text(encoding="utf-8")
    theirs_txt = Path(theirs_path).read_text(encoding="utf-8")
    res = merge_texts(
        base_txt,
        ours_txt,
        theirs_txt,
        ours_label=ours_label,
        theirs_label=theirs_label,
        strategy=strategy,
    )
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".mergewrite_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(res.merged_text.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return res
