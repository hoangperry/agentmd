"""SQLite lease-based job queue (incomplete starter)."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Job:
    job_id: int
    payload: dict[str, Any]
    status: str
    attempts: int
    max_attempts: int
    lease_owner: str | None
    lease_token: str | None
    lease_expires_at: float | None
    available_at: float
    idempotency_key: str | None
    last_error: str | None


class JobQueue:
    def __init__(self, db_path: str | Path, *, base_backoff_sec: float = 1.0) -> None:
        self.db_path = str(db_path)
        self.base_backoff_sec = base_backoff_sec
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS jobs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT, status TEXT, "
            "attempts INTEGER, max_attempts INTEGER, lease_owner TEXT, lease_token TEXT, "
            "lease_expires_at REAL, available_at REAL, idempotency_key TEXT, last_error TEXT)"
        )
        self.conn.commit()

    def enqueue(
        self,
        payload: dict[str, Any],
        *,
        max_attempts: int = 3,
        delay_sec: float = 0.0,
        idempotency_key: str | None = None,
        now: float | None = None,
    ) -> int:
        # BUG: no idempotency deduplication
        ts = time.time() if now is None else now
        cur = self.conn.execute(
            "INSERT INTO jobs (payload, status, attempts, max_attempts, available_at, idempotency_key) "
            "VALUES (?, 'pending', 0, ?, ?, ?)",
            (json.dumps(payload), max_attempts, ts + delay_sec, idempotency_key),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def acquire(self, worker_id: str, *, lease_sec: float = 30.0, now: float | None = None) -> Job | None:
        return None  # BUG: not implemented

    def ack(self, job_id: int, lease_token: str) -> bool:
        return False

    def fail(self, job_id: int, lease_token: str, error: str = "", *, now: float | None = None) -> str:
        raise NotImplementedError("fail not implemented")

    def reclaim_expired(self, *, now: float | None = None) -> list[int]:
        return []

    def get_job(self, job_id: int) -> Job | None:
        return None

    def list_dead_letters(self) -> list[Job]:
        return []
