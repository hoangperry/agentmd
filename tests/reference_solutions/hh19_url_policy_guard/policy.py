"""SSRF-safe URL canonicalizer and egress policy validator."""

from __future__ import annotations

import ipaddress
import posixpath
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from ip_guard import is_blocked_ip, parse_obfuscated_ip

_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}


class PolicyViolationError(ValueError):
    """Raised when a URL or redirect chain violates SSRF egress policy."""


@dataclass(frozen=True)
class EgressPolicy:
    allowed_schemes: frozenset[str] = frozenset({"https"})
    allowed_ports: frozenset[int] = frozenset({443})
    allowed_hosts: frozenset[str] | None = None
    deny_private_ips: bool = True
    max_redirects: int = 3
    allow_credentials: bool = False


def _normalize_path(raw_path: str) -> str:
    if not raw_path:
        return "/"
    trailing = raw_path.endswith("/")
    norm = posixpath.normpath(raw_path)
    if not norm.startswith("/"):
        norm = "/" + norm
    if trailing and not norm.endswith("/"):
        norm += "/"
    return norm


def _to_ascii_host(raw_host: str) -> str:
    cleaned = raw_host.strip().rstrip(".")
    if not cleaned:
        raise PolicyViolationError("Empty hostname")
    try:
        return cleaned.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise PolicyViolationError(f"Invalid IDNA hostname: {raw_host!r}") from exc


def canonicalize_url(raw_url: str, *, allow_credentials: bool = False) -> dict[str, Any]:
    if not isinstance(raw_url, str) or not raw_url:
        raise PolicyViolationError("URL must be a non-empty string")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in raw_url):
        raise PolicyViolationError("URL contains forbidden whitespace or control characters")
    if "\\" in raw_url:
        raise PolicyViolationError("URL contains forbidden backslash")

    parts = urlsplit(raw_url)
    scheme = parts.scheme.lower()
    if not scheme:
        raise PolicyViolationError("URL missing scheme")
    if (parts.username is not None or parts.password is not None) and not allow_credentials:
        raise PolicyViolationError("URL credentials (userinfo) are forbidden by policy")

    raw_host = parts.hostname
    if not raw_host:
        raise PolicyViolationError("URL missing hostname")

    try:
        port = parts.port
    except ValueError as exc:
        raise PolicyViolationError(f"Invalid URL port: {exc}") from exc

    if port is None:
        if scheme in _DEFAULT_PORTS:
            port = _DEFAULT_PORTS[scheme]
        else:
            raise PolicyViolationError(f"Missing port for non-standard scheme '{scheme}'")
    if not (1 <= port <= 65535):
        raise PolicyViolationError(f"Port out of range: {port}")

    # Check if host is an IP literal (standard or obfuscated)
    try:
        ip_obj = parse_obfuscated_ip(raw_host)
    except ValueError as exc:
        raise PolicyViolationError(str(exc)) from exc

    if ip_obj is not None:
        host_ascii = str(ip_obj)
        netloc_host = f"[{host_ascii}]" if isinstance(ip_obj, ipaddress.IPv6Address) else host_ascii
    else:
        host_ascii = _to_ascii_host(raw_host)
        netloc_host = host_ascii

    userinfo = ""
    if allow_credentials and parts.username is not None:
        userinfo = parts.username
        if parts.password is not None:
            userinfo += f":{parts.password}"
        userinfo += "@"

    include_port = _DEFAULT_PORTS.get(scheme) != port
    netloc = f"{userinfo}{netloc_host}:{port}" if include_port else f"{userinfo}{netloc_host}"
    norm_path = _normalize_path(parts.path)
    canonical = urlunsplit((scheme, netloc, norm_path, parts.query, ""))
    return {
        "url": canonical,
        "scheme": scheme,
        "host": host_ascii,
        "port": port,
        "path": norm_path,
        "query": parts.query,
    }


def _host_matches_allowlist(host: str, allowed_hosts: frozenset[str]) -> bool:
    for pattern in allowed_hosts:
        pat = pattern.strip().lower()
        if pat.startswith("*."):
            suffix = _to_ascii_host(pat[2:])
            if host != suffix and host.endswith("." + suffix):
                return True
        else:
            ip_pat = parse_obfuscated_ip(pat)
            target = str(ip_pat) if ip_pat is not None else _to_ascii_host(pat)
            if host == target:
                return True
    return False


def validate_url(
    raw_url: str,
    policy: EgressPolicy,
    *,
    resolver: Callable[[str], Sequence[str]] | None = None,
) -> str:
    info = canonicalize_url(raw_url, allow_credentials=policy.allow_credentials)
    scheme = info["scheme"]
    host = info["host"]
    port = info["port"]

    if scheme not in {s.lower() for s in policy.allowed_schemes}:
        raise PolicyViolationError(f"Scheme '{scheme}' not allowed by policy")
    if port not in policy.allowed_ports:
        raise PolicyViolationError(f"Port {port} not allowed by policy")

    ip_obj = parse_obfuscated_ip(host)

    if policy.deny_private_ips:
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise PolicyViolationError(f"Blocked internal hostname: {host}")
        if ip_obj is not None:
            blocked, reason = is_blocked_ip(ip_obj)
            if blocked:
                raise PolicyViolationError(f"Blocked IP {host} ({reason})")
        elif resolver is not None:
            resolved_ips = list(resolver(host))
            if not resolved_ips:
                raise PolicyViolationError(f"DNS resolver returned no addresses for {host}")
            for raw_ip in resolved_ips:
                r_ip = parse_obfuscated_ip(raw_ip)
                if r_ip is None:
                    raise PolicyViolationError(f"Invalid resolved IP '{raw_ip}' for {host}")
                blocked, reason = is_blocked_ip(r_ip)
                if blocked:
                    raise PolicyViolationError(
                        f"Host '{host}' resolved to blocked IP {r_ip} ({reason})"
                    )

    if policy.allowed_hosts is not None:
        if not _host_matches_allowlist(host, policy.allowed_hosts):
            raise PolicyViolationError(f"Host '{host}' is not in allowed_hosts")

    return str(info["url"])


def validate_redirect_chain(
    start_url: str,
    hops: Sequence[str],
    policy: EgressPolicy,
    *,
    resolver: Callable[[str], Sequence[str]] | None = None,
) -> list[str]:
    if len(hops) > policy.max_redirects:
        raise PolicyViolationError(
            f"Redirect chain length {len(hops)} exceeds max_redirects={policy.max_redirects}"
        )

    current = validate_url(start_url, policy, resolver=resolver)
    visited = {current}
    chain = [current]

    for hop in hops:
        if not isinstance(hop, str) or not hop:
            raise PolicyViolationError("Empty redirect Location header")
        if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in hop) or "\\" in hop:
            raise PolicyViolationError(f"Invalid characters in redirect Location: {hop!r}")
        resolved = urljoin(current, hop)
        next_url = validate_url(resolved, policy, resolver=resolver)
        if next_url in visited:
            raise PolicyViolationError(f"Redirect loop detected at {next_url}")
        visited.add(next_url)
        chain.append(next_url)
        current = next_url

    return chain
