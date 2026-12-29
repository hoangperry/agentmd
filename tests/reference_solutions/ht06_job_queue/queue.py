"""Reference implementation: atomic SQLite lease-based job queue."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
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


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        job_id=int(row["id"]),
        payload=json.loads(row["payload"]),
        status=str(row["status"]),
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
        lease_owner=row["lease_owner"],
        lease_token=row["lease_token"],
        lease_expires_at=float(row["lease_expires_at"]) if row["lease_expires_at"] is not None else None,
        available_at=float(row["available_at"]),
        idempotency_key=row["idempotency_key"],
        last_error=row["last_error"],
    )


class JobQueue:
    def __init__(self, db_path: str | Path, *, base_backoff_sec: float = 1.0) -> None:
        self.db_path = str(db_path)
        self.base_backoff_sec = float(base_backoff_sec)
        self.conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 30000")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL,
                    lease_owner TEXT,
                    lease_token TEXT,
                    lease_expires_at REAL,
                    available_at REAL NOT NULL,
                    idempotency_key TEXT,
                    last_error TEXT
                )
                """
            )
            self.conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_idem ON jobs(idempotency_key) WHERE idempotency_key IS NOT NULL"
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> JobQueue:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _backoff(self, attempts: int) -> float:
        return self.base_backoff_sec * (2 ** max(attempts - 1, 0))

    def enqueue(
        self,
        payload: dict[str, Any],
        *,
        max_attempts: int = 3,
        delay_sec: float = 0.0,
        idempotency_key: str | None = None,
        now: float | None = None,
    ) -> int:
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError(f"max_attempts must be >= 1, got {max_attempts!r}")
        ts = time.time() if now is None else float(now)
        avail = ts + float(delay_sec)
        encoded = json.dumps(payload, sort_keys=True)

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if idempotency_key is not None:
                existing = self.conn.execute(
                    "SELECT id FROM jobs WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing is not None:
                    self.conn.execute("COMMIT")
                    return int(existing["id"])

            cur = self.conn.execute(
                "INSERT INTO jobs (payload, status, attempts, max_attempts, available_at, idempotency_key) "
                "VALUES (?, 'pending', 0, ?, ?, ?)",
                (encoded, max_attempts, avail, idempotency_key),
            )
            jid = int(cur.lastrowid)
            self.conn.execute("COMMIT")
            return jid
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def acquire(
        self,
        worker_id: str,
        *,
        lease_sec: float = 30.0,
        now: float | None = None,
    ) -> Job | None:
        ts = time.time() if now is None else float(now)
        token = uuid.uuid4().hex
        expires = ts + float(lease_sec)

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT * FROM jobs WHERE status = 'pending' AND available_at <= ? "
                "ORDER BY available_at ASC, id ASC LIMIT 1",
                (ts,),
            ).fetchone()
            if row is None:
                self.conn.execute("COMMIT")
                return None

            jid = int(row["id"])
            self.conn.execute(
                "UPDATE jobs SET status = 'leased', attempts = attempts + 1, "
                "lease_owner = ?, lease_token = ?, lease_expires_at = ? "
                "WHERE id = ? AND status = 'pending'",
                (worker_id, token, expires, jid),
            )
            updated = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
            self.conn.execute("COMMIT")
            return _row_to_job(updated) if updated is not None else None
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def ack(self, job_id: int, lease_token: str) -> bool:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            cur = self.conn.execute(
                "UPDATE jobs SET status = 'completed', lease_owner = NULL, "
                "lease_token = NULL, lease_expires_at = NULL "
                "WHERE id = ? AND status = 'leased' AND lease_token = ?",
                (job_id, lease_token),
            )
            updated = cur.rowcount == 1
            self.conn.execute("COMMIT")
            return updated
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def fail(
        self,
        job_id: int,
        lease_token: str,
        error: str = "",
        *,
        now: float | None = None,
    ) -> str:
        ts = time.time() if now is None else float(now)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT attempts, max_attempts FROM jobs WHERE id = ? AND status = 'leased' AND lease_token = ?",
                (job_id, lease_token),
            ).fetchone()
            if row is None:
                self.conn.execute("ROLLBACK")
                raise ValueError(f"Invalid or stale lease for job_id={job_id}")

            attempts = int(row["attempts"])
            max_attempts = int(row["max_attempts"])
            if attempts >= max_attempts:
                new_status = "dead"
                self.conn.execute(
                    "UPDATE jobs SET status = 'dead', lease_owner = NULL, lease_token = NULL, "
                    "lease_expires_at = NULL, last_error = ? WHERE id = ?",
                    (error, job_id),
                )
            else:
                new_status = "pending"
                next_avail = ts + self._backoff(attempts)
                self.conn.execute(
                    "UPDATE jobs SET status = 'pending', lease_owner = NULL, lease_token = NULL, "
                    "lease_expires_at = NULL, available_at = ?, last_error = ? WHERE id = ?",
                    (next_avail, error, job_id),
                )
            self.conn.execute("COMMIT")
            return new_status
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def reclaim_expired(self, *, now: float | None = None) -> list[int]:
        ts = time.time() if now is None else float(now)
        reclaimed: list[int] = []
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            rows = self.conn.execute(
                "SELECT id, attempts, max_attempts FROM jobs "
                "WHERE status = 'leased' AND lease_expires_at <= ? ORDER BY id ASC",
                (ts,),
            ).fetchall()
            for row in rows:
                jid = int(row["id"])
                attempts = int(row["attempts"])
                max_attempts = int(row["max_attempts"])
                if attempts >= max_attempts:
                    self.conn.execute(
                        "UPDATE jobs SET status = 'dead', lease_owner = NULL, lease_token = NULL, "
                        "lease_expires_at = NULL, last_error = 'lease_expired' WHERE id = ?",
                        (jid,),
                    )
                else:
                    next_avail = ts + self._backoff(attempts)
                    self.conn.execute(
                        "UPDATE jobs SET status = 'pending', lease_owner = NULL, lease_token = NULL, "
                        "lease_expires_at = NULL, available_at = ?, last_error = 'lease_expired' WHERE id = ?",
                        (next_avail, jid),
                    )
                reclaimed.append(jid)
            self.conn.execute("COMMIT")
            return reclaimed
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def get_job(self, job_id: int) -> Job | None:
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_job(row) if row is not None else None

    def list_dead_letters(self) -> list[Job]:
        rows = self.conn.execute("SELECT * FROM jobs WHERE status = 'dead' ORDER BY id ASC").fetchall()
        return [_row_to_job(r) for r in rows]
