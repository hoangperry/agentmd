"""Reference implementation: single-step and concurrent multi-thread worker execution."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from queue import Job, JobQueue


def run_worker_once(
    queue: JobQueue,
    worker_id: str,
    handler: Callable[[Job], None],
    *,
    lease_sec: float = 30.0,
    now: float | None = None,
) -> str:
    job = queue.acquire(worker_id, lease_sec=lease_sec, now=now)
    if job is None:
        return "idle"
    assert job.lease_token is not None
    try:
        handler(job)
    except Exception as exc:
        new_status = queue.fail(job.job_id, job.lease_token, str(exc), now=now)
        return "dead" if new_status == "dead" else "retried"
    queue.ack(job.job_id, job.lease_token)
    return "completed"


def run_concurrent_workers(
    db_path: str | Path,
    num_workers: int,
    handler: Callable[[Job], None],
    *,
    lease_sec: float = 30.0,
    base_backoff_sec: float = 0.01,
) -> dict[str, int]:
    if num_workers < 1:
        raise ValueError("num_workers must be >= 1")
    counts = {"completed": 0, "retried": 0, "dead": 0}
    lock = threading.Lock()
    errors: list[BaseException] = []

    def _worker_loop(idx: int) -> None:
        wid = f"worker-{idx}"
        try:
            with JobQueue(db_path, base_backoff_sec=base_backoff_sec) as q:
                while True:
                    outcome = run_worker_once(q, wid, handler, lease_sec=lease_sec)
                    if outcome == "idle":
                        break
                    with lock:
                        counts[outcome] += 1
        except BaseException as exc:
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=_worker_loop, args=(i,)) for i in range(num_workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return counts
