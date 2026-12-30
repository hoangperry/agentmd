# Task: `hh19_url_policy_guard` — SSRF-Safe URL Canonicalizer & Egress Policy Validator

Implement a 2-file SSRF-safe URL canonicalizer, obfuscated-IP detector, and egress policy validator (`ip_guard.py`, `policy.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `ip_guard.py`
- `parse_obfuscated_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None`:
  - Strips optional IPv6 `[...]` brackets. If an IPv6 zone identifier (`%...`) is present, raises `ValueError`.
  - Parses standard IPv4 and IPv6 literals, including IPv4-mapped IPv6 (`::ffff:127.0.0.1`, `::ffff:7f00:1`, `0:0:0:0:0:ffff:169.254.169.254`).
  - Parses legacy/obfuscated IPv4 encodings used in SSRF bypasses:
    - Single 32-bit decimal/hex/octal integer (`2130706433` -> `127.0.0.1`, `0x7f000001` -> `127.0.0.1`, `017700000001` -> `127.0.0.1`).
    - Dotted octal/hex/mixed IPv4 (`0177.0.0.1`, `0x7f.0x0.0x0.0x1`, `0x7f.0.0.1`).
    - Shorthand 2-part (`a.b`, where `b` is 24-bit) and 3-part (`a.b.c`, where `c` is 16-bit) IPv4 (`127.1` -> `127.0.0.1`, `10.0.1` -> `10.0.0.1`).
  - Returns `None` if `host` is a normal DNS hostname (not a numeric/IPv6 literal).
- `is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> tuple[bool, str]`:
  - If `ip` is IPv6 with `ip.ipv4_mapped is not None`, unwraps to `ip.ipv4_mapped` FIRST!
  - Blocks:
    - Loopback (`127.0.0.0/8`, `::1`)
    - RFC 1918 private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) and IPv6 ULA (`fc00::/7`)
    - Link-local & cloud metadata (`169.254.0.0/16`, `fe80::/10`)
    - Carrier-Grade NAT (`100.64.0.0/10`)
    - Unspecified (`0.0.0.0/8`, `::`)
    - Multicast (`224.0.0.0/4`, `ff00::/8`), broadcast (`255.255.255.255`), and reserved/non-global ranges (`ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved`).
  - Returns `(True, "<reason>")` if blocked, else `(False, "")`.

### 2. `policy.py`
- `class PolicyViolationError(ValueError): pass`
- `@dataclass(frozen=True) class EgressPolicy`:
  - `allowed_schemes: frozenset[str] = frozenset({"https"})`
  - `allowed_ports: frozenset[int] = frozenset({443})`
  - `allowed_hosts: frozenset[str] | None = None` (exact ASCII lowercase hostnames or wildcard `"*.domain.tld"` matching subdomains ONLY, NOT bare `domain.tld`)
  - `deny_private_ips: bool = True`
  - `max_redirects: int = 3`
  - `allow_credentials: bool = False`
- `canonicalize_url(raw_url: str, *, allow_credentials: bool = False) -> dict[str, Any]`:
  - Rejects empty strings, ASCII control characters / whitespace / newlines (`\r`, `\n`, `\t`, spaces), and backslashes `\` in the URL/authority with `PolicyViolationError`.
  - Parses scheme, host, port, path, query; strips fragment `#...`.
  - Rejects userinfo (`user@host` or `user:pass@host`) unless `allow_credentials=True`.
  - Normalizes scheme to lowercase, strips trailing dot from DNS hostname (`example.com.` -> `example.com`), converts Unicode/IDNA hostnames to lowercase ASCII Punycode via `encode("idna").decode("ascii")` (rejecting invalid IDNA labels with `PolicyViolationError`).
  - If hostname parses via `parse_obfuscated_ip(host)`, normalizes IP representation cleanly (standard dotted IPv4 or bracketed canonical IPv6).
  - Resolves effective port (`80` for `http`, `443` for `https`; raises `PolicyViolationError` on invalid port outside `1..65535`).
  - Normalizes path dot-segments (`/a/b/../c/./d` -> `/a/c/d`, empty path -> `/`), omits default port (`80` for http, `443` for https) from canonical URL string.
  - Returns `{"url": canonical_url, "scheme": scheme, "host": host_ascii, "port": port, "path": norm_path, "query": query}`.
- `validate_url(raw_url: str, policy: EgressPolicy, *, resolver: Callable[[str], Sequence[str]] | None = None) -> str`:
  - Canonicalizes URL via `canonicalize_url(raw_url, allow_credentials=policy.allow_credentials)`.
  - Checks `scheme in policy.allowed_schemes` and `port in policy.allowed_ports`.
  - When `policy.deny_private_ips` is `True`:
    - Blocks `localhost`, `*.localhost`, `*.local`, `*.internal` immediately.
    - If `parse_obfuscated_ip(host)` returns an IP, blocks if `is_blocked_ip(ip)[0]` is `True`.
    - If `resolver` is provided (for DNS hostnames), resolves IPs via `resolver(host)`: raises `PolicyViolationError` if empty or if ANY returned IP is blocked by `is_blocked_ip(...)` (preventing dual-stack / DNS-rebinding SSRF!).
  - If `policy.allowed_hosts is not None`: verifies ASCII host matches exact allowlist entry or `*.suffix` wildcard (canonicalizing Unicode allowlist entries to Punycode too!).
  - Returns the validated canonical URL string.
- `validate_redirect_chain(start_url: str, hops: Sequence[str], policy: EgressPolicy, *, resolver: Callable[[str], Sequence[str]] | None = None) -> list[str]`:
  - Validates `start_url` first, then validates each redirect `Location` in `hops` (resolving relative URLs against the previous canonical URL using `urllib.parse.urljoin`), enforcing `len(hops) <= policy.max_redirects` and rejecting redirect cycles (revisiting an already-seen canonical URL in the chain) with `PolicyViolationError`.
  - Returns list of all validated canonical URLs `[canonical_start, canonical_hop1, ...]`.

## Constraints
- Python 3.11+ standard library only (`ipaddress`, `urllib.parse`, `posixpath`); NO `eval()` or `exec()`; NEVER make real network/DNS calls.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
