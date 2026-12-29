"""Starter implementation for h02_ini_roundtrip (incomplete/buggy)."""

from __future__ import annotations

import configparser
import io


class IniDocument:
    def __init__(self, cp: configparser.ConfigParser) -> None:
        self._cp = cp

    @classmethod
    def loads(cls, text: str) -> IniDocument:
        cp = configparser.ConfigParser()
        cp.read_string(text)
        return cls(cp)

    def dumps(self) -> str:
        buf = io.StringIO()
        self._cp.write(buf)
        return buf.getvalue()

    def get(self, section: str, key: str, default: str | None = None) -> str | None:
        return self._cp.get(section, key, fallback=default)

    def get_int(self, section: str, key: str) -> int:
        return self._cp.getint(section, key)

    def get_bool(self, section: str, key: str) -> bool:
        return self._cp.getboolean(section, key)

    def set(self, section: str, key: str, value: str) -> None:
        if not self._cp.has_section(section):
            self._cp.add_section(section)
        self._cp.set(section, key, value)
