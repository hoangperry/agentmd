"""Hierarchical multi-tenant quota engine (starter stub)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from limiter import Decision


@dataclass(frozen=True)
class ScopePolicy:
    bucket: tuple[float, float] | None = None
    window: tuple[int, float] | None = None
    carryover: tuple[int, float, int] | None = None


class HierarchicalQuotaEngine:
    def __init__(
        self,
        *,
        clock: Callable[[], float],
        global_policy: ScopePolicy | None = None,
        default_tenant_policy: ScopePolicy | None = None,
        default_user_policy: ScopePolicy | None = None,
    ) -> None:
        raise NotImplementedError("HierarchicalQuotaEngine not implemented")

    def set_tenant_policy(self, tenant_id: str, policy: ScopePolicy) -> None:
        raise NotImplementedError

    def set_user_policy(self, tenant_id: str, user_id: str, policy: ScopePolicy) -> None:
        raise NotImplementedError

    def check(self, tenant_id: str, user_id: str, *, cost: int = 1) -> Decision:
        raise NotImplementedError

    def snapshot(self, tenant_id: str, user_id: str) -> dict[str, Any]:
        raise NotImplementedError
