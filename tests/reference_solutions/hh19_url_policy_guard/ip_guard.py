"""Obfuscated IP parser and SSRF CIDR blocker."""

from __future__ import annotations

import ipaddress

_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")
_IPV4_ZERO_NET = ipaddress.IPv4Network("0.0.0.0/8")


def _parse_int_part(part: str) -> int | None:
    if not part:
        return None
    low = part.lower()
    try:
        if low.startswith("0x"):
            if len(low) == 2:
                return None
            return int(low, 16)
        if len(low) > 1 and low.startswith("0"):
            if any(ch not in "01234567" for ch in low):
                return None
            return int(low, 8)
        if not low.isdigit():
            return None
        return int(low, 10)
    except ValueError:
        return None


def parse_obfuscated_ip(
    host: str,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    text = host.strip()
    if not text:
        return None
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if "%" in text:
        raise ValueError(f"IPv6 zone identifier forbidden: {host!r}")

    # Direct standard IPv4 or IPv6
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        pass

    # Legacy/obfuscated IPv4 (1..4 parts in decimal/octal/hex)
    parts = text.split(".")
    if not (1 <= len(parts) <= 4):
        return None

    nums: list[int] = []
    for p in parts:
        val = _parse_int_part(p)
        if val is None or val < 0:
            return None
        nums.append(val)

    if len(nums) == 1:
        val = nums[0]
        if val > 0xFFFFFFFF:
            return None
        return ipaddress.IPv4Address(val)
    if len(nums) == 2:
        a, b = nums
        if a > 0xFF or b > 0xFFFFFF:
            return None
        return ipaddress.IPv4Address((a << 24) | b)
    if len(nums) == 3:
        a, b, c = nums
        if a > 0xFF or b > 0xFF or c > 0xFFFF:
            return None
        return ipaddress.IPv4Address((a << 24) | (b << 16) | c)
    a, b, c, d = nums
    if any(x > 0xFF for x in (a, b, c, d)):
        return None
    return ipaddress.IPv4Address((a << 24) | (b << 16) | (c << 8) | d)


def is_blocked_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> tuple[bool, str]:
    target: ipaddress.IPv4Address | ipaddress.IPv6Address = ip
    if isinstance(target, ipaddress.IPv6Address) and target.ipv4_mapped is not None:
        target = target.ipv4_mapped

    if target.is_loopback:
        return True, "loopback"
    if target.is_link_local:
        return True, "link_local"
    if target.is_unspecified:
        return True, "unspecified"
    if target.is_multicast:
        return True, "multicast"
    if isinstance(target, ipaddress.IPv4Address):
        if target in _CGNAT_NET:
            return True, "cgnat"
        if target in _IPV4_ZERO_NET:
            return True, "unspecified_net"
        if str(target) == "255.255.255.255":
            return True, "broadcast"
    if target.is_private:
        return True, "private"
    if target.is_reserved:
        return True, "reserved"
    return False, ""
