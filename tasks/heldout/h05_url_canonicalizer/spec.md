# Task: `h05_url_canonicalizer` — Secure RFC 3986 URL Canonicalizer

Implement a strict, security-aware URL canonicalizer in `url_canonicalizer.py` using Python 3.11+ standard library only.

## Required Public API (`url_canonicalizer.py`)

`canonicalize_url(url: str, *, drop_fragment: bool = True) -> str`

- **Security & Validation (`ValueError`):**
  - Only `http` and `https` schemes are allowed (case-insensitive on input, normalized to lowercase).
  - MUST reject `javascript:`, `data:`, `vbscript:`, `file:`, `ftp:`, relative URLs without scheme/host, URLs containing ASCII control characters (`\r`, `\n`, `\t`, `\x00`) or unencoded spaces, missing hostname, or invalid ports (`<= 0` or `> 65535`).
- **Normalization Rules:**
  - Lowercase scheme and hostname (preserving IPv6 brackets like `[::1]`).
  - Strip default ports (`:80` for `http`, `:443` for `https`); preserve non-default ports (e.g. `:8080`).
  - Normalize path dot-segments per RFC 3986 (`.`, `..`, clamping `..` at root `/`). Empty path normalizes to `/`. Preserve trailing slash on directory paths (e.g. `/a/b/` -> `/a/b/`, `/a/b/..` -> `/a/`).
  - Normalize percent-encoding in path: decode RFC 3986 unreserved characters (`A-Za-z0-9-._~`) and uppercase hex digits for remaining percent-escapes (e.g. `%2f` -> `%2F`, `%7e` -> `~`).
  - Sort query parameters deterministically by `(key, value)` preserving duplicate keys and empty values (e.g. `?b=2&a=2&a=1&empty=` -> `?a=1&a=2&b=2&empty=`), re-encoded cleanly with uppercase hex.
  - When `drop_fragment=True` (default), omit `#fragment`; when `drop_fragment=False`, preserve `#fragment`.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
