# Task: `hh17_rate_quota_engine` — Hierarchical Token-Bucket, Sliding-Window & Burst-Carryover Quota Engine

Implement a 3-file deterministic multi-tenant hierarchical rate & quota engine (`clock.py`, `limiter.py`, `quota.py`) using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `clock.py`
- `class MonotonicClock`:
  - `__init__(self, start: float = 0.0)`: initializes deterministic monotonic clock at `float(start)`.
  - `now(self) -> float`
  - `advance(self, seconds: float) -> float`: validates `seconds >= 0` (else `ValueError`), advances clock, returns new timestamp.

### 2. `limiter.py`
- `@dataclass(frozen=True) class Decision`:
  - `allowed: bool`
  - `remaining: float`
  - `retry_after: float` (`0.0` when allowed, exact non-negative seconds until sufficient capacity is available when denied)
  - `denied_by: str | None = None`
- `class TokenBucket`:
  - `__init__(self, capacity: float, refill_rate: float, *, clock: Callable[[], float])`:
    - Validates `capacity > 0` and `refill_rate > 0` (else `ValueError`). Starts full (`tokens = capacity`).
  - `peek(self) -> float`: refills based on `dt = max(0.0, clock() - last_refill)` capped at `capacity`, returns available tokens.
  - `can_acquire(self, cost: float = 1.0) -> tuple[bool, float, float]`:
    - Validates `cost > 0` and `cost <= capacity` (else `ValueError`).
    - Returns `(allowed, remaining_if_acquired_or_current, retry_after)` WITHOUT mutating tokens (other than refilling to `now`).
    - When denied: `retry_after = (cost - current_tokens) / refill_rate`.
  - `try_acquire(self, cost: float = 1.0) -> Decision`:
    - Atomically checks & consumes `cost` only if `allowed`; never consumes on denial.
  - `consume(self, cost: float) -> float`: deducts `cost` (after refill) and returns remaining tokens.
- `class SlidingWindowLog`:
  - `__init__(self, limit: int, window_seconds: float, *, clock: Callable[[], float])`:
    - Validates `limit >= 1` and `window_seconds > 0` (else `ValueError`).
  - Tracks exact `(timestamp, cost)` entries, pruning expired entries where `ts <= now - window_seconds`.
  - `can_acquire(self, cost: int = 1) -> tuple[bool, float, float]`:
    - Validates `cost >= 1` and `cost <= limit` (else `ValueError`).
    - If `used + cost <= limit`: returns `(True, float(limit - used - cost), 0.0)`.
    - Else: finds the earliest expiry timestamp among oldest entries whose removal frees at least `(used + cost) - limit` units, returning `retry_after = max(0.0, (expiry_ts + window_seconds) - now)`!
  - `try_acquire(self, cost: int = 1) -> Decision`: consumes only when allowed.
  - `consume(self, cost: int) -> float`: appends `(now, cost)` and returns remaining capacity.
- `class CarryoverPeriodQuota`:
  - Periodic quota with **burst carryover** from unused capacity of previous completed periods:
  - `__init__(self, limit: int, period_seconds: float, *, max_carryover: int = 0, clock: Callable[[], float])`:
    - Validates `limit >= 1`, `period_seconds > 0`, `max_carryover >= 0` (else `ValueError`).
    - Starts at `period_index = int(now // period_seconds)` with `available = limit`.
    - When `now` advances by `k >= 1` whole periods:
      - After period 1 completes, unused `available` rolls over capped at `max_carryover`, so new period starts with `limit + min(max_carryover, available)`.
      - If multiple empty periods pass (`k >= 2`), unused budget continues accumulating and capping at `max_carryover`, so after `k` periods `carry = min(max_carryover, available + (k - 1) * limit)` and new period starts with `limit + carry`!
  - `can_acquire(self, cost: int = 1) -> tuple[bool, float, float]`:
    - Validates `cost >= 1` and `cost <= limit + max_carryover` (else `ValueError`).
    - If `available >= cost`: `(True, float(available - cost), 0.0)`.
    - Else: `retry_after = ((period_index + 1) * period_seconds) - now` (exact time until next period replenishment!).
  - `try_acquire(self, cost: int = 1) -> Decision` and `consume(self, cost: int) -> float`.

### 3. `quota.py`
- `@dataclass(frozen=True) class ScopePolicy`:
  - `bucket: tuple[float, float] | None = None` (`(capacity, refill_rate)`)
  - `window: tuple[int, float] | None = None` (`(limit, window_seconds)`)
  - `carryover: tuple[int, float, int] | None = None` (`(limit, period_seconds, max_carryover)`)
- `class HierarchicalQuotaEngine`:
  - `__init__(self, *, clock: Callable[[], float], global_policy: ScopePolicy | None = None, default_tenant_policy: ScopePolicy | None = None, default_user_policy: ScopePolicy | None = None)`
  - `set_tenant_policy(self, tenant_id: str, policy: ScopePolicy) -> None`
  - `set_user_policy(self, tenant_id: str, user_id: str, policy: ScopePolicy) -> None`
  - `check(self, tenant_id: str, user_id: str, *, cost: int = 1) -> Decision`:
    - Evaluates all active limiters across `"global"`, `"tenant:<tenant_id>"`, and `"user:<tenant_id>/<user_id>"` in a **strict two-phase all-or-nothing transaction**:
      - **Phase 1 (Check ALL scopes without consuming):** calls `can_acquire(cost)` on every limiter across all three scopes.
      - If ANY limiter denies: consumes **NOTHING** anywhere (ZERO quota leak!), returns `Decision(allowed=False, remaining=min_remaining_of_deniers, retry_after=max_retry_after_across_all_deniers, denied_by=scope_of_max_retry_after)` (tie-break `denied_by` in order `global` -> `tenant` -> `user`!).
      - **Phase 2 (Commit ALL scopes):** consumes `cost` on every limiter across all three scopes, returning `Decision(allowed=True, remaining=min_remaining_across_all_scopes, retry_after=0.0, denied_by=None)`.
  - `snapshot(self, tenant_id: str, user_id: str) -> dict[str, Any]`: returns current available capacities per active scope/limiter without mutating consumed state.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
