"""Strict TOML 1.0 subset parser (incomplete starter)."""

from __future__ import annotations

from typing import Any


def loads(text: str) -> dict[str, Any]:
    """Minimal naive key=value parser (missing tables, escapes, arrays, datetimes, validation)."""
    result: dict[str, Any] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        val = val.strip()
        if val.startswith('"') and val.endswith('"'):
            result[key] = val[1:-1]
        elif val in ("true", "false"):
            result[key] = val == "true"
        else:
            try:
                result[key] = int(val)
            except ValueError:
                result[key] = val
    return result
