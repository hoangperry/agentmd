"""Reference solution for h05_url_canonicalizer."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

_ALLOWED_SCHEMES = {"http": 80, "https": 443}
_UNRESERVED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_PCT_RE = re.compile(r"%([0-9A-Fa-f]{2})")


def _normalize_percent_encoding(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        hex_digits = match.group(1)
        code = int(hex_digits, 16)
        ch = chr(code)
        if code < 128 and ch in _UNRESERVED:
            return ch
        return f"%{hex_digits.upper()}"

    return _PCT_RE.sub(_repl, text)


def _remove_dot_segments(path: str) -> str:
    if not path:
        return "/"
    trailing_slash = path.endswith("/") or path.endswith("/.") or path.endswith("/..") or path in {".", ".."}
    segments: list[str] = []
    for seg in path.split("/"):
        if seg == "" or seg == ".":
            continue
        if seg == "..":
            if segments:
                segments.pop()
        else:
            segments.append(seg)
    if not segments:
        return "/"
    joined = "/" + "/".join(segments)
    if trailing_slash and not joined.endswith("/"):
        joined += "/"
    return joined


def canonicalize_url(url: str, *, drop_fragment: bool = True) -> str:
    if not isinstance(url, str) or not url:
        raise ValueError("URL must be a non-empty string")
    for ch in url:
        if ord(ch) <= 0x20 or ord(ch) == 0x7F:
            raise ValueError("URL contains disallowed whitespace or control character")

    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise ValueError(f"Disallowed URL scheme: {scheme!r}")

    hostname = parts.hostname
    if not hostname:
        raise ValueError("URL is missing hostname")

    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in URL: {url!r}") from exc

    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"Port out of range: {port}")

    host_norm = hostname.lower()
    if ":" in host_norm and not host_norm.startswith("["):
        host_norm = f"[{host_norm}]"

    default_port = _ALLOWED_SCHEMES[scheme]
    if port is not None and port != default_port:
        netloc = f"{host_norm}:{port}"
    else:
        netloc = host_norm

    if parts.username is not None:
        userinfo = quote(unquote(parts.username), safe="")
        if parts.password is not None:
            userinfo += ":" + quote(unquote(parts.password), safe="")
        netloc = f"{userinfo}@{netloc}"

    norm_path = _normalize_percent_encoding(_remove_dot_segments(parts.path or "/"))

    if parts.query:
        q_pairs = parse_qsl(parts.query, keep_blank_values=True)
        q_pairs.sort(key=lambda kv: (kv[0], kv[1]))
        norm_query = urlencode(q_pairs, doseq=True)
    else:
        norm_query = ""

    frag = "" if drop_fragment else parts.fragment
    return urlunsplit((scheme, netloc, norm_path, norm_query, frag))
