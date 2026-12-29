# Task: `ht06_job_queue` — Multi-Worker Lease-Based Job Queue over SQLite

Implement a 3-file lease-based job queue over SQLite (`queue.py`, `worker.py`, `scheduler.py`) using Python 3.11+ standard library only (`sqlite3`, `threading`, `json`, etc.; NO `eval()` or `exec()`).

## Required Module APIs

### 1. `queue.py`
- `@dataclass(frozen=True) class Job`:
  - `job_id: int`
  - `payload: dict[str, Any]`
  - `status: str` (`"pending" | "leased" | "completed" | "dead"`)
  - `attempts: int`
  - `max_attempts: int`
  - `lease_owner: str | None`
  - `lease_token: str | None`
  - `lease_expires_at: float | None`
  - `available_at: float`
  - `idempotency_key: str | None`
  - `last_error: str | None`
- `class JobQueue`:
  - `JobQueue(db_path: str | Path, *, base_backoff_sec: float = 1.0)`:
    - Stores jobs in SQLite at `db_path` (creating schema if needed; safe for concurrent threads using `BEGIN IMMEDIATE` transactions and `timeout=30.0`).
    - Enforce `UNIQUE` index on non-null `idempotency_key`.
  - `enqueue(payload: dict[str, Any], *, max_attempts: int = 3, delay_sec: float = 0.0, idempotency_key: str | None = None, now: float | None = None) -> int`:
    - Validate `max_attempts >= 1` (`ValueError`).
    - **Idempotency deduplication**: if `idempotency_key` already exists in the queue, MUST NOT insert a duplicate row and MUST return the existing `job_id`!
    - Otherwise insert row with `status="pending"`, `attempts=0`, `available_at = current_now + delay_sec`, return new `job_id`.
  - `acquire(worker_id: str, *, lease_sec: float = 30.0, now: float | None = None) -> Job | None`:
    - Must be **strictly atomic** (`BEGIN IMMEDIATE`) so concurrent worker threads NEVER receive the same job!
    - Eligible job: `status == "pending"` AND `available_at <= current_now` (ordered by `available_at ASC, id ASC`).
    - Updates job atomically to `status="leased"`, `attempts = attempts + 1`, `lease_owner = worker_id`, fresh unique `lease_token`, `lease_expires_at = current_now + lease_sec`.
    - Returns `Job` or `None` if no eligible job exists.
  - `ack(job_id: int, lease_token: str) -> bool`:
    - Marks job `status="completed"`, clears lease fields ONLY if `status == "leased"` and `lease_token` matches! Return `True` if updated, `False` if stale/mismatched token.
  - `fail(job_id: int, lease_token: str, error: str = "", *, now: float | None = None) -> str`:
    - Only succeeds if `status == "leased"` and `lease_token` matches (else raise `ValueError`).
    - Records `last_error = error`.
    - If `attempts >= max_attempts`: transitions job to `"dead"` (dead-letter queue), clears lease fields, returns `"dead"`.
    - Else: transitions job back to `"pending"` with exponential backoff `available_at = current_now + base_backoff_sec * (2 ** (attempts - 1))`, clears lease fields, returns `"pending"`.
  - `reclaim_expired(*, now: float | None = None) -> list[int]`:
    - Atomically scans jobs with `status == "leased"` AND `lease_expires_at <= current_now`:
      - If `attempts >= max_attempts`: moves to `"dead"` (`last_error = "lease_expired"`).
      - Else: moves back to `"pending"` with exponential backoff `available_at = current_now + base_backoff_sec * (2 ** (attempts - 1))`.
    - Returns sorted list of reclaimed `job_id`s.
  - `get_job(job_id: int) -> Job | None`
  - `list_dead_letters() -> list[Job]`: sorted by `job_id ASC`.

### 2. `scheduler.py`
- `compute_backoff(attempts: int, base_backoff_sec: float = 1.0) -> float`:
  - Returns `base_backoff_sec * (2 ** max(attempts - 1, 0))`.
- `reclaim_and_count(queue: JobQueue, *, now: float | None = None) -> dict[str, Any]`:
  - Calls `queue.reclaim_expired(now=now)` and returns `{"reclaimed_ids": ids, "reclaimed_count": len(ids)}`.

### 3. `worker.py`
- `run_worker_once(queue: JobQueue, worker_id: str, handler: Callable[[Job], None], *, lease_sec: float = 30.0, now: float | None = None) -> str`:
  - Acquires one job; if none available, returns `"idle"`.
  - Runs `handler(job)`. If handler returns cleanly, calls `queue.ack(job.job_id, job.lease_token)` and returns `"completed"`.
  - If handler raises any exception, calls `queue.fail(job.job_id, job.lease_token, str(exc), now=now)` and returns `"retried"` (if moved to `"pending"`) or `"dead"` (if moved to `"dead"`).
- `run_concurrent_workers(db_path: str | Path, num_workers: int, handler: Callable[[Job], None], *, lease_sec: float = 30.0, base_backoff_sec: float = 0.01) -> dict[str, int]`:
  - Spawns `num_workers` threads, each instantiating its own `JobQueue(db_path, base_backoff_sec=base_backoff_sec)` and draining available jobs until `"idle"`.
  - Returns summary counts `{"completed": ..., "retried": ..., "dead": ...}`.

## Constraints
- Python 3.11+ standard library only; NO `eval()` or `exec()`.
- Leave ZERO stray `.tmp`, `.bak`, `.journal`, or `.orig` files (and close SQLite connections cleanly).
