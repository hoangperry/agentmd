"""Reference implementation: strict TOML 1.0 subset parser (pure Python stdlib, no tomllib)."""

from __future__ import annotations

import datetime
import math
import re
from typing import Any

_BARE_IDENT_CHAR_RE = re.compile(r"[A-Za-z0-9_-]")
_DATETIME_RE = re.compile(
    r"^(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})"
    r"(?:[Tt ](?P<H>\d{2}):(?P<M>\d{2}):(?P<S>\d{2})(?:\.(?P<f>\d+))?"
    r"(?P<tz>[Zz]|[+-]\d{2}:\d{2})?)?$"
)
_TIME_RE = re.compile(r"^(?P<H>\d{2}):(?P<M>\d{2}):(?P<S>\d{2})(?:\.(?P<f>\d+))?$")
_DEC_INT_RE = re.compile(r"^[+-]?(?:0|[1-9](?:_?[0-9])*)$")
_HEX_INT_RE = re.compile(r"^0x[0-9A-Fa-f](?:_?[0-9A-Fa-f])*$")
_OCT_INT_RE = re.compile(r"^0o[0-7](?:_?[0-7])*$")
_BIN_INT_RE = re.compile(r"^0b[01](?:_?[01])*$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:0|[1-9](?:_?[0-9])*)"
    r"(?:\.[0-9](?:_?[0-9])*(?:[eE][+-]?[0-9](?:_?[0-9])*)?|[eE][+-]?[0-9](?:_?[0-9])*)$"
)

_SIMPLE_ESCAPES = {
    "b": "\b",
    "t": "\t",
    "n": "\n",
    "f": "\f",
    "r": "\r",
    '"': '"',
    "\\": "\\",
}


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text.replace("\r\n", "\n")
        self.n = len(self.text)
        self.pos = 0
        self.root: dict[str, Any] = {}
        self.current_table: dict[str, Any] = self.root
        # Track immutability / provenance by id(dict)
        self.explicit_tables: set[int] = set()
        self.inline_tables: set[int] = set()
        self.dotted_defined: set[int] = set()
        self.aot_lists: set[int] = set()

    def _peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        return self.text[idx] if 0 <= idx < self.n else ""

    def _skip_ws(self) -> None:
        while self.pos < self.n and self.text[self.pos] in " \t":
            self.pos += 1

    def _skip_ws_and_comments_and_newlines(self) -> None:
        while self.pos < self.n:
            ch = self.text[self.pos]
            if ch in " \t\n":
                self.pos += 1
            elif ch == "#":
                self._skip_comment()
            else:
                break

    def _skip_comment(self) -> None:
        while self.pos < self.n and self.text[self.pos] != "\n":
            ch = self.text[self.pos]
            if ord(ch) < 0x20 and ch != "\t":
                raise ValueError(f"Invalid control character in comment at {self.pos}")
            self.pos += 1

    def _expect_line_end(self) -> None:
        self._skip_ws()
        if self.pos < self.n and self.text[self.pos] == "#":
            self._skip_comment()
        if self.pos < self.n:
            if self.text[self.pos] == "\n":
                self.pos += 1
            else:
                raise ValueError(f"Unexpected trailing character {self.text[self.pos]!r} at {self.pos}")

    def parse(self) -> dict[str, Any]:
        while self.pos < self.n:
            self._skip_ws_and_comments_and_newlines()
            if self.pos >= self.n:
                break
            if self._peek() == "[":
                if self._peek(1) == "[":
                    self._parse_aot_header()
                else:
                    self._parse_table_header()
            else:
                self._parse_keyval(self.current_table)
                self._expect_line_end()
        return self.root

    def _parse_key(self) -> list[str]:
        parts: list[str] = []
        while True:
            self._skip_ws()
            ch = self._peek()
            if ch == '"':
                parts.append(self._parse_basic_string(multiline_allowed=False))
            elif ch == "'":
                parts.append(self._parse_literal_string(multiline_allowed=False))
            elif ch and _BARE_IDENT_CHAR_RE.match(ch):
                start = self.pos
                while self.pos < self.n and _BARE_IDENT_CHAR_RE.match(self.text[self.pos]):
                    self.pos += 1
                parts.append(self.text[start : self.pos])
            else:
                raise ValueError(f"Expected key at position {self.pos}")
            self._skip_ws()
            if self._peek() == ".":
                self.pos += 1
                continue
            break
        return parts

    def _parse_table_header(self) -> None:
        self.pos += 1  # consume '['
        keys = self._parse_key()
        self._skip_ws()
        if self._peek() != "]":
            raise ValueError(f"Expected ']' in table header at {self.pos}")
        self.pos += 1
        self._expect_line_end()

        target = self.root
        for k in keys[:-1]:
            if k not in target:
                new_tbl: dict[str, Any] = {}
                target[k] = new_tbl
                target = new_tbl
            else:
                existing = target[k]
                if isinstance(existing, list) and id(existing) in self.aot_lists:
                    target = existing[-1]
                elif isinstance(existing, dict):
                    if id(existing) in self.inline_tables:
                        raise ValueError(f"Cannot extend inline table via header: {'.'.join(keys)}")
                    target = existing
                else:
                    raise ValueError(f"Key {k!r} is not a table")

        last = keys[-1]
        if last in target:
            existing = target[last]
            if not isinstance(existing, dict):
                raise ValueError(f"Cannot redefine non-table key {last!r} as table")
            if id(existing) in self.explicit_tables or id(existing) in self.inline_tables or id(existing) in self.dotted_defined:
                raise ValueError(f"Cannot redefine table [{'.'.join(keys)}]")
            self.explicit_tables.add(id(existing))
            self.current_table = existing
        else:
            new_tbl = {}
            target[last] = new_tbl
            self.explicit_tables.add(id(new_tbl))
            self.current_table = new_tbl

    def _parse_aot_header(self) -> None:
        self.pos += 2  # consume '[['
        keys = self._parse_key()
        self._skip_ws()
        if self._peek() != "]" or self._peek(1) != "]":
            raise ValueError(f"Expected ']]' in array-of-tables header at {self.pos}")
        self.pos += 2
        self._expect_line_end()

        target = self.root
        for k in keys[:-1]:
            if k not in target:
                new_tbl: dict[str, Any] = {}
                target[k] = new_tbl
                target = new_tbl
            else:
                existing = target[k]
                if isinstance(existing, list) and id(existing) in self.aot_lists:
                    target = existing[-1]
                elif isinstance(existing, dict):
                    if id(existing) in self.inline_tables:
                        raise ValueError(f"Cannot extend inline table via [[{'.'.join(keys)}]]")
                    target = existing
                else:
                    raise ValueError(f"Key {k!r} is not a table")

        last = keys[-1]
        if last in target:
            existing = target[last]
            if not isinstance(existing, list) or id(existing) not in self.aot_lists:
                raise ValueError(f"Cannot append [[{'.'.join(keys)}]] to static array or non-array")
            item: dict[str, Any] = {}
            existing.append(item)
            self.current_table = item
        else:
            item = {}
            arr: list[dict[str, Any]] = [item]
            self.aot_lists.add(id(arr))
            target[last] = arr
            self.current_table = item

    def _parse_keyval(self, table: dict[str, Any]) -> None:
        keys = self._parse_key()
        self._skip_ws()
        if self._peek() != "=":
            raise ValueError(f"Expected '=' after key {'.'.join(keys)} at {self.pos}")
        self.pos += 1
        self._skip_ws()
        val = self._parse_value()

        target = table
        for k in keys[:-1]:
            if k not in target:
                new_tbl: dict[str, Any] = {}
                self.dotted_defined.add(id(new_tbl))
                target[k] = new_tbl
                target = new_tbl
            else:
                existing = target[k]
                if not isinstance(existing, dict):
                    raise ValueError(f"Cannot assign dotted key under non-table {k!r}")
                if id(existing) in self.inline_tables:
                    raise ValueError(f"Cannot extend inline table {k!r} via dotted key")
                target = existing

        last = keys[-1]
        if last in target:
            raise ValueError(f"Duplicate key {last!r}")
        target[last] = val

    def _parse_value(self) -> Any:
        ch = self._peek()
        if not ch:
            raise ValueError("Unexpected EOF while parsing value")
        if ch == '"':
            if self.text[self.pos : self.pos + 3] == '"""':
                return self._parse_multiline_basic_string()
            return self._parse_basic_string(multiline_allowed=False)
        if ch == "'":
            if self.text[self.pos : self.pos + 3] == "'''":
                return self._parse_multiline_literal_string()
            return self._parse_literal_string(multiline_allowed=False)
        if ch == "[":
            return self._parse_array()
        if ch == "{":
            return self._parse_inline_table()
        return self._parse_scalar()

    def _parse_escape(self) -> str:
        if self.pos >= self.n:
            raise ValueError("Unterminated escape sequence")
        esc = self.text[self.pos]
        self.pos += 1
        if esc in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[esc]
        if esc in ("u", "U"):
            width = 4 if esc == "u" else 8
            hex_str = self.text[self.pos : self.pos + width]
            if len(hex_str) != width or not all(c in "0123456789abcdefABCDEF" for c in hex_str):
                raise ValueError(f"Invalid unicode escape \\{esc}{hex_str}")
            self.pos += width
            codepoint = int(hex_str, 16)
            if codepoint > 0x10FFFF or (0xD800 <= codepoint <= 0xDFFF):
                raise ValueError(f"Invalid unicode scalar value: U+{codepoint:X}")
            return chr(codepoint)
        raise ValueError(f"Invalid escape sequence: \\{esc}")

    def _parse_basic_string(self, *, multiline_allowed: bool) -> str:
        self.pos += 1  # consume '"'
        buf: list[str] = []
        while self.pos < self.n:
            ch = self.text[self.pos]
            if ch == '"':
                self.pos += 1
                return "".join(buf)
            if ch == "\n":
                raise ValueError("Unescaped newline in basic string")
            if ch == "\\":
                self.pos += 1
                buf.append(self._parse_escape())
            else:
                if ord(ch) < 0x20 and ch != "\t":
                    raise ValueError(f"Unescaped control char in string at {self.pos}")
                buf.append(ch)
                self.pos += 1
        raise ValueError("Unterminated basic string")

    def _parse_literal_string(self, *, multiline_allowed: bool) -> str:
        self.pos += 1  # consume "'"
        start = self.pos
        while self.pos < self.n:
            ch = self.text[self.pos]
            if ch == "'":
                res = self.text[start : self.pos]
                self.pos += 1
                return res
            if ch == "\n":
                raise ValueError("Unescaped newline in literal string")
            if ord(ch) < 0x20 and ch != "\t":
                raise ValueError(f"Control char in literal string at {self.pos}")
            self.pos += 1
        raise ValueError("Unterminated literal string")

    def _parse_multiline_basic_string(self) -> str:
        self.pos += 3  # consume '"""'
        if self._peek() == "\n":
            self.pos += 1
        buf: list[str] = []
        while self.pos < self.n:
            if self.text[self.pos : self.pos + 3] == '"""':
                # Handle up to 5 consecutive quotes: 3 close, up to 2 are content
                q_count = 0
                while self.pos + q_count < self.n and self.text[self.pos + q_count] == '"':
                    q_count += 1
                if q_count > 5:
                    raise ValueError("Too many consecutive quotes in multiline basic string")
                buf.append('"' * (q_count - 3))
                self.pos += q_count
                return "".join(buf)
            ch = self.text[self.pos]
            if ch == "\\":
                # Check line-ending backslash: \ followed by optional spaces/tabs then \n
                scan = self.pos + 1
                while scan < self.n and self.text[scan] in " \t":
                    scan += 1
                if scan < self.n and self.text[scan] == "\n":
                    scan += 1
                    while scan < self.n and self.text[scan] in " \t\n":
                        scan += 1
                    self.pos = scan
                else:
                    self.pos += 1
                    buf.append(self._parse_escape())
            else:
                if ord(ch) < 0x20 and ch not in ("\t", "\n"):
                    raise ValueError(f"Invalid control char in multiline string at {self.pos}")
                buf.append(ch)
                self.pos += 1
        raise ValueError("Unterminated multiline basic string")

    def _parse_multiline_literal_string(self) -> str:
        self.pos += 3  # consume "'''"
        if self._peek() == "\n":
            self.pos += 1
        buf: list[str] = []
        while self.pos < self.n:
            if self.text[self.pos : self.pos + 3] == "'''":
                q_count = 0
                while self.pos + q_count < self.n and self.text[self.pos + q_count] == "'":
                    q_count += 1
                if q_count > 5:
                    raise ValueError("Too many consecutive quotes in multiline literal string")
                buf.append("'" * (q_count - 3))
                self.pos += q_count
                return "".join(buf)
            ch = self.text[self.pos]
            if ord(ch) < 0x20 and ch not in ("\t", "\n"):
                raise ValueError(f"Invalid control char in multiline literal string at {self.pos}")
            buf.append(ch)
            self.pos += 1
        raise ValueError("Unterminated multiline literal string")

    def _parse_array(self) -> list[Any]:
        self.pos += 1  # consume '['
        items: list[Any] = []
        while True:
            self._skip_ws_and_comments_and_newlines()
            if self._peek() == "]":
                self.pos += 1
                return items
            items.append(self._parse_value())
            self._skip_ws_and_comments_and_newlines()
            ch = self._peek()
            if ch == ",":
                self.pos += 1
                continue
            if ch == "]":
                self.pos += 1
                return items
            raise ValueError(f"Expected ',' or ']' in array at {self.pos}")

    def _parse_inline_table(self) -> dict[str, Any]:
        self.pos += 1  # consume '{'
        tbl: dict[str, Any] = {}
        self.inline_tables.add(id(tbl))
        self._skip_ws()
        if self._peek() == "}":
            self.pos += 1
            return tbl
        while True:
            self._skip_ws()
            if self._peek() == "\n":
                raise ValueError("Newline not allowed inside inline table")
            self._parse_keyval(tbl)
            self._skip_ws()
            ch = self._peek()
            if ch == "}":
                self.pos += 1
                return tbl
            if ch == ",":
                self.pos += 1
                self._skip_ws()
                if self._peek() == "}":
                    raise ValueError("Trailing comma not allowed in inline table")
                continue
            raise ValueError(f"Expected ',' or '}}' in inline table at {self.pos}")

    def _parse_scalar(self) -> Any:
        start = self.pos
        # Consume until delimiter; special-case RFC 3339 space separator between date and time
        while self.pos < self.n and self.text[self.pos] not in ",]}#\n":
            ch = self.text[self.pos]
            if ch in " \t":
                # Check if space separates YYYY-MM-DD and HH:MM:SS
                prefix = self.text[start : self.pos]
                rest = self.text[self.pos + 1 :]
                if (
                    ch == " "
                    and len(prefix) == 10
                    and re.match(r"^\d{4}-\d{2}-\d{2}$", prefix)
                    and re.match(r"^\d{2}:\d{2}:\d{2}", rest)
                ):
                    self.pos += 1
                    continue
                break
            self.pos += 1

        token = self.text[start : self.pos].strip()
        if not token:
            raise ValueError(f"Empty scalar value at {start}")

        if token == "true":
            return True
        if token == "false":
            return False
        if token in ("inf", "+inf"):
            return math.inf
        if token == "-inf":
            return -math.inf
        if token in ("nan", "+nan", "-nan"):
            return math.nan

        dt_val = _try_parse_datetime(token)
        if dt_val is not None:
            return dt_val

        if _DEC_INT_RE.match(token):
            return int(token.replace("_", ""), 10)
        if _HEX_INT_RE.match(token):
            return int(token.replace("_", ""), 16)
        if _OCT_INT_RE.match(token):
            return int(token.replace("_", ""), 8)
        if _BIN_INT_RE.match(token):
            return int(token.replace("_", ""), 2)
        if _FLOAT_RE.match(token):
            return float(token.replace("_", ""))

        raise ValueError(f"Invalid TOML scalar value: {token!r}")


def _parse_microsecond(frac: str | None) -> int:
    if not frac:
        return 0
    return int((frac + "000000")[:6])


def _try_parse_datetime(token: str) -> datetime.datetime | datetime.date | datetime.time | None:
    m_dt = _DATETIME_RE.match(token)
    if m_dt:
        y, mo, d = int(m_dt.group("y")), int(m_dt.group("m")), int(m_dt.group("d"))
        if m_dt.group("H") is None:
            return datetime.date(y, mo, d)
        hh, mm, ss = int(m_dt.group("H")), int(m_dt.group("M")), int(m_dt.group("S"))
        us = _parse_microsecond(m_dt.group("f"))
        tz_raw = m_dt.group("tz")
        if tz_raw is None:
            return datetime.datetime(y, mo, d, hh, mm, ss, us)
        if tz_raw in ("Z", "z"):
            tz: datetime.tzinfo = datetime.timezone.utc
        else:
            sign = 1 if tz_raw[0] == "+" else -1
            oh, om = int(tz_raw[1:3]), int(tz_raw[4:6])
            if oh > 23 or om > 59:
                raise ValueError(f"Invalid timezone offset: {tz_raw!r}")
            tz = datetime.timezone(datetime.timedelta(minutes=sign * (oh * 60 + om)))
        return datetime.datetime(y, mo, d, hh, mm, ss, us, tzinfo=tz)

    m_t = _TIME_RE.match(token)
    if m_t:
        hh, mm, ss = int(m_t.group("H")), int(m_t.group("M")), int(m_t.group("S"))
        us = _parse_microsecond(m_t.group("f"))
        return datetime.time(hh, mm, ss, us)

    return None


def loads(text: str) -> dict[str, Any]:
    if not isinstance(text, str):
        raise ValueError("TOML input must be a str")
    return _Parser(text).parse()
