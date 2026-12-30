"""Obfuscated IP parser and SSRF CIDR blocker (starter stub)."""

from __future__ import annotations

import ipaddress


def parse_obfuscated_ip(
    host: str,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def is_blocked_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> tuple[bool, str]:
    # BUG: misses ipv4_mapped, CGNAT, metadata, unspecified, etc.
    if ip.is_loopback:
        return True, "loopback"
    return False, ""
