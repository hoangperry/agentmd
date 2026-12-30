"""Deterministic canonical YAML-subset emitter."""

from __future__ import annotations

import re
from typing import Any

_INT_RE = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(r"^[+-]?(?:[0-9]+\.[0-9]+|[0-9]+(?:[eE][+-]?[0-9]+))$")
_RESERVED = {"null", "~", "true", "false"}


def _needs_quoting(s: str) -> bool:
    if not s or s != s.strip():
        return True
    if s in _RESERVED or _INT_RE.match(s) or _FLOAT_RE.match(s):
        return True
    if any(ch in s for ch in (":", "#", "[", "]", "{", "}", ",", '"', "'", "\n", "\r", "\t", "\\")):
        return True
    if s[0] in {"-", "&", "*", "!", "|", ">", "?"}:
        return True
    return False


def _quote_string(s: str) -> str:
    escaped = (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


def _format_scalar(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        return _quote_string(val) if _needs_quoting(val) else val
    raise TypeError(f"Unsupported YAML type: {type(val).__name__}")


def _emit(obj: Any, level: int, indent: int, lines: list[str]) -> None:
    pad = " " * (level * indent)
    if isinstance(obj, dict):
        if not obj:
            lines.append(f"{pad}{{}}")
            return
        for key in sorted(obj.keys(), key=str):
            k_str = _format_scalar(str(key))
            val = obj[key]
            if isinstance(val, (dict, list)) and val:
                lines.append(f"{pad}{k_str}:")
                _emit(val, level + 1, indent, lines)
            elif isinstance(val, dict):
                lines.append(f"{pad}{k_str}: {{}}")
            elif isinstance(val, list):
                lines.append(f"{pad}{k_str}: []")
            else:
                lines.append(f"{pad}{k_str}: {_format_scalar(val)}")
        return

    if isinstance(obj, list):
        if not obj:
            lines.append(f"{pad}[]")
            return
        for item in obj:
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{pad}-")
                _emit(item, level + 1, indent, lines)
            elif isinstance(item, dict):
                lines.append(f"{pad}- {{}}")
            elif isinstance(item, list):
                lines.append(f"{pad}- []")
            else:
                lines.append(f"{pad}- {_format_scalar(item)}")
        return

    lines.append(f"{pad}{_format_scalar(obj)}")


def dump_canonical_yaml(obj: Any, *, indent: int = 2) -> str:
    if indent < 1:
        raise ValueError("indent must be >= 1")
    lines: list[str] = []
    _emit(obj, 0, indent, lines)
    return "\n".join(lines) + "\n"
