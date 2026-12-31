"""Tiny string normalization helpers for the offline agentmd quickstart demo."""

from __future__ import annotations

import re


def normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def slugify(text: str) -> str:
    ascii_only = text.encode("ascii", errors="ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")


def truncate_ellipsis(text: str, max_len: int) -> str:
    if max_len < 1:
        raise ValueError("max_len must be >= 1")
    cleaned = normalize_whitespace(text)
    if len(cleaned) <= max_len:
        return cleaned
    if max_len == 1:
        return "\u2026"
    cut = cleaned[: max_len - 1].rstrip(" .,:;-")
    return f"{cut}\u2026" if cut else cleaned[: max_len - 1] + "\u2026"
