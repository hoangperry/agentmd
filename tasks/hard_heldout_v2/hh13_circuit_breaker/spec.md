# Task: `hh13_circuit_breaker` — Debug & Fix Retry + Circuit Breaker + Bulkhead Scheduler

You are given a buggy 4-file resilience library (`clock.py`, `breaker.py`, `retry.py`, `bulkhead.py`). Fix all state-machine, sliding-window, backoff, concurrency, and leak bugs using Python 3.11+ standard library only (NO `eval()` or `exec()`).

## Required Module APIs

### 1. `clock.py`
- `class FakeClock`:
  - Thread-safe deterministic injectable clock initialized at `start: float = 0.0`.
  - `now(self) -> float`: returns current simulated timestamp.
  - `advance(self, seconds: float) -> float`: validates `seconds >= 0` (else `ValueError`), advances clock by `seconds`, returns new time.
  - `sleep(self, seconds: float) -> None`: records `seconds` in `self.sleeps: list[float]` and advances clock by `seconds` (validates `seconds >= 0`).

### 2. `breaker.py`
- `class CircuitOpenError(RuntimeError): pass`
- `class CircuitState(Enum)`: `CLOSED = "closed"`, `OPEN = "open"`, `HALF_OPEN = "half_open"`
- `class CircuitBreaker`:
  - `__init__(self, *, failure_threshold: int = 3, recovery_timeout: float = 10.0, half_open_max_calls: int = 1, success_threshold: int = 2, window_seconds: float | None = None, clock: Callable[[], float] = time.monotonic)`:
    - Validate `failure_threshold >= 1`, `recovery_timeout > 0`, `half_open_max_calls >= 1`, `success_threshold >= 1`, and `window_seconds is None or window_seconds > 0` (else `ValueError`).
    - Thread-safe with `threading.RLock`.
  - `@property def state(self) -> CircuitState`:
    - Dynamically transitions `OPEN -> HALF_OPEN` once `clock() - opened_at >= recovery_timeout` (resetting `half_open_successes = 0` and `half_open_in_flight = 0`).
  - `call(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T`:
    - Checks state under lock BEFORE executing `fn` (releases lock while `fn` runs!):
      - `OPEN`: increments `rejected_calls` and raises `CircuitOpenError`.
      - `HALF_OPEN`: if `half_open_in_flight >= half_open_max_calls`, increments `rejected_calls` and raises `CircuitOpenError`; otherwise increments `half_open_in_flight` and runs `fn` (ALWAYS decrementing `half_open_in_flight` in `finally`!).
      - `CLOSED`: runs `fn`.
    - On `fn` returning normally:
      - In `HALF_OPEN`: increments `half_open_successes`; once `half_open_successes >= success_threshold`, transitions to `CLOSED` and clears failure timestamps.
      - In `CLOSED`: prunes expired failure timestamps if `window_seconds` is set (consecutive-only reset ONLY when `window_seconds is None`!).
    - On `fn` raising an exception:
      - In `HALF_OPEN`: immediately re-opens circuit (`OPEN`, `opened_at = clock()`, `half_open_successes = 0`) and re-raises exception!
      - In `CLOSED`: records failure timestamp `now = clock()`, prunes timestamps `< now - window_seconds` (if `window_seconds` is set), and if failure count `>= failure_threshold`, transitions to `OPEN` (`opened_at = now`). Re-raises original exception.
  - `stats(self) -> dict[str, Any]`:
    - Returns `{"state": self.state.value, "failures_in_window": int, "half_open_in_flight": int, "half_open_successes": int, "total_calls": int, "rejected_calls": int}` (pruning expired timestamps when `window_seconds` is set).

### 3. `retry.py`
- `@dataclass(frozen=True) class RetryPolicy`:
  - `max_attempts: int = 3` (`>= 1`)
  - `base_delay: float = 0.1` (`>= 0`)
  - `max_delay: float = 2.0` (`>= 0`)
  - `backoff_factor: float = 2.0` (`>= 1.0`)
  - `retry_on: tuple[type[BaseException], ...] = (RuntimeError,)`
  - `jitter_fn: Callable[[float], float] | None = None`
- `execute_with_retry(fn: Callable[[], T], policy: RetryPolicy, *, sleep_fn: Callable[[float], None] = time.sleep, breaker: CircuitBreaker | None = None) -> T`:
  - Executes up to `policy.max_attempts` attempts (routing through `breaker.call(fn)` if `breaker is not None`, else `fn()`).
  - NEVER retries `CircuitOpenError` — immediately re-raises it!
  - NEVER retries exceptions that are not instances of `policy.retry_on` — immediately re-raises them!
  - After a retryable failure on attempt `k < max_attempts`, computes `delay = min(policy.max_delay, policy.base_delay * (policy.backoff_factor ** (k - 1)))`; if `policy.jitter_fn` is set, applies `delay = max(0.0, float(policy.jitter_fn(delay)))`, and calls `sleep_fn(delay)`.
  - MUST NOT call `sleep_fn` after the final failed attempt; re-raises the final exception.

### 4. `bulkhead.py`
- `class BulkheadRejectedError(RuntimeError): pass`
- `class Bulkhead`:
  - `__init__(self, max_concurrent: int, max_queue: int = 0)`: requires `max_concurrent >= 1` and `max_queue >= 0` (else `ValueError`).
  - Thread-safe execution slot limiter using `threading.Condition`:
  - `submit(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T`:
    - If `active < max_concurrent`: immediately acquires active slot.
    - Else if `queued < max_queue`: increments `queued`, waits on condition until `active < max_concurrent`, then decrements `queued` and acquires active slot.
    - Else: increments `rejected` and immediately raises `BulkheadRejectedError`.
    - Tracks `peak_active = max(peak_active, active)`.
    - Runs `fn(*args, **kwargs)` OUTSIDE the lock, incrementing `completed` on return or `failed` on exception, and ALWAYS releasing the active slot and notifying a waiting thread in `finally` (ZERO permit leaks!).
  - `stats(self) -> dict[str, int]`: returns `{"active", "queued", "completed", "failed", "rejected", "peak_active"}`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files.
