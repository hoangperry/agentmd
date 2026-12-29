"""Reference solution for t08_diff_applier."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NO_NEWLINE = "\\ No newline at end of file"


def _strip_line_ending(line: str) -> str:
    return line[:-1] if line.endswith("\n") else line


def _parse_hunks(diff_text: str) -> list[dict]:
    raw_lines = diff_text.splitlines()
    hunks: list[dict] = []
    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]
        if line.startswith("--- ") or line.startswith("+++ ") or line.startswith("diff ") or line.startswith("index "):
            i += 1
            continue
        m = _HUNK_RE.match(line)
        if not m:
            if not line.strip():
                i += 1
                continue
            raise ValueError(f"Unexpected line outside hunk: {line!r}")

        old_start = int(m.group(1))
        old_count = int(m.group(2)) if m.group(2) is not None else 1
        new_start = int(m.group(3))
        new_count = int(m.group(4)) if m.group(4) is not None else 1
        i += 1

        ops: list[tuple[str, str, bool]] = []  # (tag, text, has_newline)
        seen_old = 0
        seen_new = 0
        while i < len(raw_lines) and not _HUNK_RE.match(raw_lines[i]):
            cur = raw_lines[i]
            if cur == _NO_NEWLINE:
                if not ops:
                    raise ValueError("Unexpected '\\ No newline at end of file' at start of hunk")
                tag, txt, _ = ops[-1]
                ops[-1] = (tag, txt, False)
                i += 1
                continue
            if cur.startswith("--- ") or cur.startswith("+++ "):
                break
            if not cur:
                # Empty context line in unified diff may omit trailing space in some diffs
                tag, txt = " ", ""
            else:
                tag, txt = cur[0], cur[1:]
            if tag not in {" ", "-", "+"}:
                raise ValueError(f"Invalid hunk line prefix: {cur!r}")
            ops.append((tag, txt, True))
            if tag in {" ", "-"}:
                seen_old += 1
            if tag in {" ", "+"}:
                seen_new += 1
            i += 1

        if seen_old != old_count or seen_new != new_count:
            raise ValueError(
                f"Hunk line count mismatch: expected -{old_count},+{new_count}, got -{seen_old},+{seen_new}"
            )

        hunks.append(
            {
                "old_start": old_start,
                "old_count": old_count,
                "new_start": new_start,
                "new_count": new_count,
                "ops": ops,
            }
        )

    if not hunks and diff_text.strip():
        raise ValueError("No valid unified diff hunks found")
    return hunks


def apply_unified_diff(original_text: str, diff_text: str) -> str:
    if not diff_text.strip():
        return original_text

    hunks = _parse_hunks(diff_text)
    orig_lines = original_text.splitlines(keepends=True)

    out_lines: list[str] = []
    orig_cursor = 0  # 0-based index into orig_lines

    for hunk in hunks:
        old_start = hunk["old_start"]
        old_count = hunk["old_count"]

        if old_count == 0:
            target_idx = old_start  # Insert after old_start (0 => index 0)
        else:
            if old_start < 1:
                raise ValueError(f"Invalid old_start={old_start} for non-empty hunk")
            target_idx = old_start - 1

        if target_idx < orig_cursor:
            raise ValueError("Overlapping or out-of-order hunks")
        if target_idx > len(orig_lines):
            raise ValueError(f"Hunk start {old_start} out of range for file with {len(orig_lines)} lines")

        # Copy untouched lines before this hunk
        out_lines.extend(orig_lines[orig_cursor:target_idx])
        cur = target_idx

        for tag, txt, has_nl in hunk["ops"]:
            if tag in {" ", "-"}:
                if cur >= len(orig_lines):
                    raise ValueError(f"Hunk extends past end of file at line {cur + 1}")
                actual_raw = orig_lines[cur]
                actual_txt = _strip_line_ending(actual_raw)
                actual_has_nl = actual_raw.endswith("\n")
                if actual_txt != txt:
                    raise ValueError(
                        f"Context/deletion mismatch at line {cur + 1}: expected {txt!r}, got {actual_txt!r}"
                    )
                if not has_nl and actual_has_nl:
                    raise ValueError(f"Expected no trailing newline at line {cur + 1}")
                if tag == " ":
                    out_lines.append(actual_raw)
                cur += 1
            elif tag == "+":
                out_lines.append(txt + ("\n" if has_nl else ""))

        orig_cursor = cur

    out_lines.extend(orig_lines[orig_cursor:])
    return "".join(out_lines)


def apply_diff_to_file(file_path: str | Path, diff_text: str) -> None:
    path = Path(file_path)
    original = path.read_text(encoding="utf-8")
    updated = apply_unified_diff(original, diff_text)

    fd, tmp_name = tempfile.mkstemp(prefix=".diffapply_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(updated)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
