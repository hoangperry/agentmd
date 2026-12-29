"""Starter implementation for t08_diff_applier (buggy)."""

from __future__ import annotations

import re
from pathlib import Path

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def apply_unified_diff(original_text: str, diff_text: str) -> str:
    lines = original_text.splitlines(keepends=True)
    diff_lines = diff_text.splitlines(keepends=True)
    i = 0
    while i < len(diff_lines):
        m = _HUNK_RE.match(diff_lines[i])
        if not m:
            i += 1
            continue
        old_start = int(m.group(1))
        i += 1
        idx = max(0, old_start - 1)
        new_chunk: list[str] = []
        old_len = 0
        while i < len(diff_lines) and not diff_lines[i].startswith("@@ "):
            dl = diff_lines[i]
            if dl.startswith(" "):
                new_chunk.append(dl[1:])
                old_len += 1
            elif dl.startswith("-"):
                old_len += 1
            elif dl.startswith("+"):
                new_chunk.append(dl[1:])
            i += 1
        lines[idx : idx + old_len] = new_chunk
    return "".join(lines)


def apply_diff_to_file(file_path: str | Path, diff_text: str) -> None:
    p = Path(file_path)
    updated = apply_unified_diff(p.read_text(encoding="utf-8"), diff_text)
    p.write_text(updated, encoding="utf-8")
