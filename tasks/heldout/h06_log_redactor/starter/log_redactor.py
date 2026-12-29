"""Starter implementation for h06_log_redactor (incomplete/buggy)."""

from __future__ import annotations

import re


def redact_text(text: str) -> str:
    return re.sub(r"sk-[A-Za-z0-9]+", "[REDACTED]", text)


def redact_json_line(line: str) -> str:
    return redact_text(line)
