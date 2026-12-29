# Task: `t06_rate_limiter` — Thread-Safe Token-Bucket Rate Limiter

Implement a thread-safe per-key token-bucket rate limiter with bounded memory eviction in `rate_limiter.py` using Python 3.11+ standard library only.

## Required Public API (`rate_limiter.py`)

`class RateLimiter`:
- `__init__(self, rate_per_sec: float, capacity: int, *, max_keys: int = 1000, idle_ttl_sec: float = 60.0, clock: Callable[[], float] = time.monotonic)`
  - Validates `rate_per_sec > 0`, `capacity >= 1`, `max_keys >= 1`, `idle_ttl_sec > 0`; raises `ValueError` otherwise.
- `allow(self, key: str, cost: float = 1.0) -> bool`
  - Raises `ValueError` if `cost <= 0`.
  - If `cost > capacity`, returns `False` without consuming tokens.
  - Refills bucket by `max(0.0, now - last_ts) * rate_per_sec`, capped at `capacity`.
  - Consumes `cost` tokens and returns `True` iff available tokens `>= cost` (with floating-point tolerance `1e-12` at exact boundary); otherwise consumes nothing and returns `False`.
  - Must be **strictly thread-safe** under concurrent multi-threaded bursts (never allowing more than `capacity` requests in an instant burst).
  - Evicts expired idle keys (`now - last_seen > idle_ttl_sec`), and if inserting a new key would exceed `max_keys`, evicts the least-recently-used key so stored keys NEVER exceed `max_keys`.
- `retry_after(self, key: str, cost: float = 1.0) -> float`
  - Raises `ValueError` if `cost <= 0` or `cost > capacity`.
  - Returns `0.0` if `cost` tokens are currently available for `key`, else the non-negative seconds `(cost - available) / rate_per_sec` until available (without mutating/consuming tokens).
- `active_keys(self) -> int`
  - Prunes idle keys expired by `idle_ttl_sec` and returns the current number of tracked keys.

## Constraints
- Python 3.11+ standard library only, no `eval`/`exec`.
- Leave the workspace clean of stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
