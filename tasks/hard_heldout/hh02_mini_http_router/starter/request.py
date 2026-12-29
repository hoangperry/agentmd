"""HTTP Request/Response models and parser (incomplete starter)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote


class BadRequestError(ValueError):
    pass


@dataclass
class Request:
    method: str
    raw_target: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: bytes = b""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Response:
    status: int
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)


def parse_request(
    method: str,
    raw_target: str,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> Request:
    # BUG: naive unquote without traversal, %00, or malformed escape checks
    if "?" in raw_target:
        raw_path, raw_q = raw_target.split("?", 1)
    else:
        raw_path, raw_q = raw_target, ""
    return Request(
        method=method.upper(),
        raw_target=raw_target,
        path=unquote(raw_path),
        query=parse_qs(raw_q),
        headers={k.lower(): v for k, v in (headers or {}).items()},
        body=body,
    )
