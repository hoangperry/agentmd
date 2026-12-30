"""Tar member path and permission sanitizer (starter stub)."""

from __future__ import annotations

from pathlib import Path


class ArchiveSecurityError(ValueError):
    """Raised when an archive member violates extraction security policy."""


def sanitize_member_path(raw_name: str, dest_root: Path) -> Path:
    # BUG: does not block .., absolute paths, backslashes, or NUL bytes
    return dest_root / raw_name


def sanitize_mode(raw_mode: int, *, is_dir: bool = False) -> int:
    # BUG: preserves setuid/setgid/world-writable bits
    return raw_mode
