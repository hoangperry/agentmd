"""Tar member path and permission sanitizer."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class ArchiveSecurityError(ValueError):
    """Raised when an archive member violates extraction security policy."""


def sanitize_member_path(raw_name: str, dest_root: Path) -> Path:
    if not isinstance(raw_name, str) or not raw_name:
        raise ArchiveSecurityError("Empty archive member path")
    if "\x00" in raw_name:
        raise ArchiveSecurityError("NUL byte forbidden in archive member path")
    if "\\" in raw_name:
        raise ArchiveSecurityError(f"Backslash forbidden in archive member path: {raw_name!r}")
    if raw_name.startswith("/") or _WIN_DRIVE_RE.match(raw_name):
        raise ArchiveSecurityError(f"Absolute or drive-prefixed path forbidden: {raw_name!r}")

    posix = PurePosixPath(raw_name)
    parts: list[str] = []
    for part in posix.parts:
        if part in {"", "."}:
            continue
        if part == "..":
            raise ArchiveSecurityError(f"Path traversal '..' forbidden: {raw_name!r}")
        if _WIN_DRIVE_RE.match(part):
            raise ArchiveSecurityError(f"Drive-prefixed path segment forbidden: {raw_name!r}")
        parts.append(part)

    if not parts:
        raise ArchiveSecurityError(f"Archive member resolves to destination root: {raw_name!r}")

    root_resolved = Path(dest_root).resolve()
    candidate = root_resolved.joinpath(*parts).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ArchiveSecurityError(f"Path escapes destination root: {raw_name!r}") from exc
    if candidate == root_resolved:
        raise ArchiveSecurityError(f"Archive member resolves to destination root: {raw_name!r}")
    return candidate


def sanitize_mode(raw_mode: int, *, is_dir: bool = False) -> int:
    # Strip setuid (0o4000), setgid (0o2000), sticky (0o1000), and world-writable (0o002)
    cleaned = int(raw_mode) & 0o0755
    return (cleaned | 0o0700) if is_dir else (cleaned | 0o0600)
