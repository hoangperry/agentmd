"""Two-phase atomic hierarchical multi-tenant quota engine."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from limiter import CarryoverPeriodQuota, Decision, SlidingWindowLog, TokenBucket


@dataclass(frozen=True)
class ScopePolicy:
    bucket: tuple[float, float] | None = None
    window: tuple[int, float] | None = None
    carryover: tuple[int, float, int] | None = None


class _ScopeLimiters:
    def __init__(self, policy: ScopePolicy, clock: Callable[[], float]) -> None:
        self.bucket = (
            TokenBucket(policy.bucket[0], policy.bucket[1], clock=clock)
            if policy.bucket is not None
            else None
        )
        self.window = (
            SlidingWindowLog(policy.window[0], policy.window[1], clock=clock)
            if policy.window is not None
            else None
        )
        self.carryover = (
            CarryoverPeriodQuota(
                policy.carryover[0],
                policy.carryover[1],
                max_carryover=policy.carryover[2],
                clock=clock,
            )
            if policy.carryover is not None
            else None
        )

    def all_limiters(self) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        if self.bucket is not None:
            out.append(("bucket", self.bucket))
        if self.window is not None:
            out.append(("window", self.window))
        if self.carryover is not None:
            out.append(("carryover", self.carryover))
        return out


class HierarchicalQuotaEngine:
    def __init__(
        self,
        *,
        clock: Callable[[], float],
        global_policy: ScopePolicy | None = None,
        default_tenant_policy: ScopePolicy | None = None,
        default_user_policy: ScopePolicy | None = None,
    ) -> None:
        self._clock = clock
        self._global_scope = (
            _ScopeLimiters(global_policy, clock) if global_policy is not None else None
        )
        self._default_tenant_policy = default_tenant_policy
        self._default_user_policy = default_user_policy
        self._tenant_policies: dict[str, ScopePolicy] = {}
        self._user_policies: dict[tuple[str, str], ScopePolicy] = {}
        self._tenant_scopes: dict[str, _ScopeLimiters] = {}
        self._user_scopes: dict[tuple[str, str], _ScopeLimiters] = {}

    def set_tenant_policy(self, tenant_id: str, policy: ScopePolicy) -> None:
        self._tenant_policies[tenant_id] = policy
        self._tenant_scopes[tenant_id] = _ScopeLimiters(policy, self._clock)

    def set_user_policy(self, tenant_id: str, user_id: str, policy: ScopePolicy) -> None:
        key = (tenant_id, user_id)
        self._user_policies[key] = policy
        self._user_scopes[key] = _ScopeLimiters(policy, self._clock)

    def _get_scopes(self, tenant_id: str, user_id: str) -> list[tuple[str, _ScopeLimiters]]:
        scopes: list[tuple[str, _ScopeLimiters]] = []
        if self._global_scope is not None:
            scopes.append(("global", self._global_scope))

        if tenant_id not in self._tenant_scopes:
            pol = self._tenant_policies.get(tenant_id, self._default_tenant_policy)
            if pol is not None:
                self._tenant_scopes[tenant_id] = _ScopeLimiters(pol, self._clock)
        if tenant_id in self._tenant_scopes:
            scopes.append((f"tenant:{tenant_id}", self._tenant_scopes[tenant_id]))

        ukey = (tenant_id, user_id)
        if ukey not in self._user_scopes:
            pol = self._user_policies.get(ukey, self._default_user_policy)
            if pol is not None:
                self._user_scopes[ukey] = _ScopeLimiters(pol, self._clock)
        if ukey in self._user_scopes:
            scopes.append((f"user:{tenant_id}/{user_id}", self._user_scopes[ukey]))
        return scopes

    def check(self, tenant_id: str, user_id: str, *, cost: int = 1) -> Decision:
        if cost < 1:
            raise ValueError("cost must be >= 1")
        scopes = self._get_scopes(tenant_id, user_id)
        if not scopes:
            return Decision(allowed=True, remaining=float("inf"), retry_after=0.0, denied_by=None)

        # Phase 1: Check ALL active limiters without consuming anything
        denials: list[tuple[float, int, str, float]] = []
        active_limiters: list[Any] = []
        for scope_order, (scope_name, scope_obj) in enumerate(scopes):
            for _, lim in scope_obj.all_limiters():
                active_limiters.append(lim)
                ok, rem, retry = lim.can_acquire(cost)
                if not ok:
                    denials.append((retry, scope_order, scope_name, rem))

        if denials:
            # Pick max retry_after; tie-break by earliest scope_order (global -> tenant -> user)
            best = max(denials, key=lambda d: (d[0], -d[1]))
            min_rem = min(d[3] for d in denials)
            return Decision(
                allowed=False,
                remaining=min_rem,
                retry_after=best[0],
                denied_by=best[2],
            )

        # Phase 2: All checks passed -> commit consumption atomically
        remainings = [lim.consume(cost) for lim in active_limiters]
        return Decision(
            allowed=True,
            remaining=min(remainings) if remainings else float("inf"),
            retry_after=0.0,
            denied_by=None,
        )

    def snapshot(self, tenant_id: str, user_id: str) -> dict[str, Any]:
        scopes = self._get_scopes(tenant_id, user_id)
        snap: dict[str, Any] = {}
        for scope_name, scope_obj in scopes:
            snap[scope_name] = {
                kind: round(lim.peek(), 6) for kind, lim in scope_obj.all_limiters()
            }
        return snap
