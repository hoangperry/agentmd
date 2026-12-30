"""URL canonicalizer and egress policy validator (starter stub)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any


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


def canonicalize_url(raw_url: str, *, allow_credentials: bool = False) -> dict[str, Any]:
    raise NotImplementedError("canonicalize_url not implemented")


def validate_url(
    raw_url: str,
    policy: EgressPolicy,
    *,
    resolver: Callable[[str], Sequence[str]] | None = None,
) -> str:
    raise NotImplementedError("validate_url not implemented")


def validate_redirect_chain(
    start_url: str,
    hops: Sequence[str],
    policy: EgressPolicy,
    *,
    resolver: Callable[[str], Sequence[str]] | None = None,
) -> list[str]:
    raise NotImplementedError("validate_redirect_chain not implemented")
