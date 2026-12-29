"""Starter implementation for h05_url_canonicalizer (incomplete/buggy)."""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def canonicalize_url(url: str, *, drop_fragment: bool = True) -> str:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path or "/"
    frag = "" if drop_fragment else parts.fragment
    return urlunsplit((scheme, netloc, path, parts.query, frag))
