"""Reference implementation: traversal-safe HTTP request parser and models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class BadRequestError(ValueError):
    """Raised when an HTTP request target is malformed or unsafe."""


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


_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


def _strict_percent_decode(raw: str, *, plus_as_space: bool = False, reject_slashes: bool = False) -> str:
    if "\x00" in raw or (reject_slashes and "\\" in raw):
        raise BadRequestError("Disallowed NUL or backslash character")
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "%":
            if i + 2 >= n or raw[i + 1] not in _HEX_CHARS or raw[i + 2] not in _HEX_CHARS:
                raise BadRequestError(f"Malformed percent-encoding at index {i}")
            byte_val = int(raw[i + 1 : i + 3], 16)
            if byte_val == 0:
                raise BadRequestError("NUL byte (%00) disallowed")
            if reject_slashes and byte_val in (0x2F, 0x5C):
                raise BadRequestError("Encoded path separator disallowed in path segment")
            out.append(byte_val)
            i += 3
        elif ch == "+" and plus_as_space:
            out.append(0x20)
            i += 1
        else:
            out.extend(ch.encode("utf-8"))
            i += 1
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BadRequestError("Invalid UTF-8 in percent-encoded sequence") from exc


def _parse_path(raw_path: str) -> str:
    if not raw_path or not raw_path.startswith("/"):
        raise BadRequestError("Request target path must start with '/'")
    if "\x00" in raw_path or "\\" in raw_path:
        raise BadRequestError("Disallowed character in path")

    if raw_path == "/":
        return "/"

    trimmed = raw_path[1:]
    if trimmed.endswith("/"):
        trimmed = trimmed[:-1]
    if not trimmed:
        return "/"

    raw_segments = trimmed.split("/")
    decoded_segments: list[str] = []
    for seg in raw_segments:
        if not seg:
            raise BadRequestError("Empty path segment (double slash) disallowed")
        dec = _strict_percent_decode(seg, plus_as_space=False, reject_slashes=True)
        if dec in (".", ".."):
            raise BadRequestError(f"Path traversal segment disallowed: {seg!r}")
        decoded_segments.append(dec)
    return "/" + "/".join(decoded_segments)


def _parse_query(raw_query: str) -> dict[str, list[str]]:
    if not raw_query:
        return {}
    buckets: dict[str, list[str]] = {}
    for pair in raw_query.split("&"):
        if not pair:
            continue
        if "=" in pair:
            raw_k, raw_v = pair.split("=", 1)
        else:
            raw_k, raw_v = pair, ""
        k = _strict_percent_decode(raw_k, plus_as_space=True, reject_slashes=False)
        v = _strict_percent_decode(raw_v, plus_as_space=True, reject_slashes=False)
        buckets.setdefault(k, []).append(v)
    return {k: buckets[k] for k in sorted(buckets)}


def parse_request(
    method: str,
    raw_target: str,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> Request:
    if not isinstance(method, str) or not method.strip():
        raise BadRequestError("HTTP method must be non-empty")
    if not isinstance(raw_target, str) or not raw_target.startswith("/"):
        raise BadRequestError("Request target must start with '/'")

    if "?" in raw_target:
        raw_path, raw_query = raw_target.split("?", 1)
    else:
        raw_path, raw_query = raw_target, ""

    path = _parse_path(raw_path)
    query = _parse_query(raw_query)
    norm_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    return Request(
        method=method.strip().upper(),
        raw_target=raw_target,
        path=path,
        query=query,
        headers=norm_headers,
        body=body,
    )
