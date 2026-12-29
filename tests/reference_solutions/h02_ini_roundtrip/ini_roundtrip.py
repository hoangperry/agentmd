"""Reference solution for h02_ini_roundtrip."""

from __future__ import annotations

from dataclasses import dataclass

_BOOL_TRUE = {"true", "yes", "on", "1"}
_BOOL_FALSE = {"false", "no", "off", "0"}


@dataclass
class _Line:
    kind: str  # "raw", "section", "kv"
    raw: str
    section: str | None = None
    key: str | None = None
    value: str | None = None


def _decode_value(raw_val: str) -> str:
    s = raw_val.strip()
    if not s:
        return ""
    if s[0] == '"':
        out: list[str] = []
        i = 1
        closed = False
        while i < len(s):
            ch = s[i]
            if ch == "\\":
                if i + 1 >= len(s):
                    raise ValueError("Trailing backslash inside quoted INI value")
                nxt = s[i + 1]
                esc_map = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "#": "#", ";": ";"}
                out.append(esc_map.get(nxt, nxt))
                i += 2
            elif ch == '"':
                closed = True
                i += 1
                break
            else:
                out.append(ch)
                i += 1
        if not closed:
            raise ValueError("Unterminated quoted string in INI value")
        trailing = s[i:].strip()
        if trailing and trailing[0] not in {"#", ";"}:
            raise ValueError(f"Unexpected trailing characters after quoted value: {trailing!r}")
        return "".join(out)

    # Unquoted value: handle escapes \# \; and strip unescaped inline comments
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            esc_map = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "#": "#", ";": ";"}
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
        if ch in {"#", ";"}:
            break
        out.append(ch)
        i += 1
    return "".join(out).rstrip()


def _encode_value(value: str) -> str:
    needs_quote = (
        value == ""
        or value[0].isspace()
        or value[-1].isspace()
        or any(ch in value for ch in ("#", ";", "\n", "\t", '"', "\\"))
    )
    if not needs_quote:
        return value
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


class IniDocument:
    def __init__(self, lines: list[_Line], trailing_newline: bool = True) -> None:
        self._lines = lines
        self._trailing_newline = trailing_newline

    @classmethod
    def loads(cls, text: str) -> IniDocument:
        trailing_nl = text.endswith("\n") if text else True
        lines: list[_Line] = []
        current_section: str | None = None

        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped or stripped[0] in {"#", ";"}:
                lines.append(_Line(kind="raw", raw=raw_line, section=current_section))
                continue

            if stripped.startswith("["):
                if "]" not in stripped:
                    raise ValueError(f"Unclosed section header at line {lineno}: {raw_line!r}")
                end_idx = stripped.index("]")
                sec_name = stripped[1:end_idx].strip()
                rest = stripped[end_idx + 1 :].strip()
                if not sec_name or (rest and rest[0] not in {"#", ";"}):
                    raise ValueError(f"Invalid section header at line {lineno}: {raw_line!r}")
                current_section = sec_name
                lines.append(_Line(kind="section", raw=raw_line, section=sec_name))
                continue

            if "=" not in raw_line:
                raise ValueError(f"Expected key=value at line {lineno}: {raw_line!r}")
            if current_section is None:
                raise ValueError(f"Key outside section at line {lineno}: {raw_line!r}")

            key_part, val_part = raw_line.split("=", 1)
            key = key_part.strip()
            if not key:
                raise ValueError(f"Empty key at line {lineno}")
            decoded = _decode_value(val_part)
            lines.append(
                _Line(
                    kind="kv",
                    raw=raw_line,
                    section=current_section,
                    key=key,
                    value=decoded,
                )
            )

        return cls(lines, trailing_newline=trailing_nl)

    def dumps(self) -> str:
        body = "\n".join(item.raw for item in self._lines)
        if body and self._trailing_newline:
            return body + "\n"
        return body

    def _find_kv(self, section: str, key: str) -> _Line | None:
        for item in self._lines:
            if item.kind == "kv" and item.section == section and item.key == key:
                return item
        return None

    def get(self, section: str, key: str, default: str | None = None) -> str | None:
        found = self._find_kv(section, key)
        if found is None:
            return default
        return found.value

    def get_int(self, section: str, key: str) -> int:
        found = self._find_kv(section, key)
        if found is None or found.value is None:
            raise KeyError((section, key))
        raw = found.value.strip()
        if not raw or (raw[0] in "+-" and not raw[1:].isdigit()) or (raw[0] not in "+-" and not raw.isdigit()):
            raise ValueError(f"Not a valid integer for [{section}].{key}: {found.value!r}")
        return int(raw)

    def get_bool(self, section: str, key: str) -> bool:
        found = self._find_kv(section, key)
        if found is None or found.value is None:
            raise KeyError((section, key))
        low = found.value.strip().lower()
        if low in _BOOL_TRUE:
            return True
        if low in _BOOL_FALSE:
            return False
        raise ValueError(f"Not a valid boolean for [{section}].{key}: {found.value!r}")

    def set(self, section: str, key: str, value: str) -> None:
        if not isinstance(value, str):
            value = str(value)
        encoded = _encode_value(value)
        new_raw = f"{key} = {encoded}"

        existing = self._find_kv(section, key)
        if existing is not None:
            existing.value = value
            existing.raw = new_raw
            return

        # Find section header and insert after last non-blank line in that section
        sec_idx: int | None = None
        for idx, item in enumerate(self._lines):
            if item.kind == "section" and item.section == section:
                sec_idx = idx
                break

        if sec_idx is not None:
            insert_at = sec_idx + 1
            for idx in range(sec_idx + 1, len(self._lines)):
                if self._lines[idx].kind == "section":
                    break
                if self._lines[idx].kind == "kv" or self._lines[idx].raw.strip():
                    insert_at = idx + 1
            self._lines.insert(
                insert_at,
                _Line(kind="kv", raw=new_raw, section=section, key=key, value=value),
            )
            return

        # Append new section at end
        if self._lines and self._lines[-1].raw.strip():
            self._lines.append(_Line(kind="raw", raw="", section=None))
        self._lines.append(_Line(kind="section", raw=f"[{section}]", section=section))
        self._lines.append(_Line(kind="kv", raw=new_raw, section=section, key=key, value=value))
