"""#18 Persistent Async Job Queue with Background Worker, Progress, Cancellation & SSE Updates."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .security import get_output_dir


class JobCancelled(Exception):
    pass


class StudioJobQueue:
    """SQLite-persisted background job queue so heavy AI/Blender tasks never freeze the UI."""

    def __init__(self, db_path: Optional[Path] = None, max_workers: int = 2) -> None:
        self.db_path = db_path or (get_output_dir() / "jobs.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cf-job")
        self._init_db()
        self._recover_interrupted_jobs()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=15.0)
        c.row_factory = sqlite3.Row
        return c

    def _init_db(self) -> None:
        with closing(self._conn()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT,
                    error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )

    def _recover_interrupted_jobs(self) -> None:
        """Mark any jobs left in 'running'/'queued' from an abrupt server restart as 'interrupted'."""
        now = time.time()
        with closing(self._conn()) as conn, conn:
            conn.execute(
                "UPDATE jobs SET status='interrupted', message='Server restarted before completion', updated_at=? WHERE status IN ('queued', 'running')",
                (now,),
            )

    def _update(self, job_id: str, **fields: Any) -> None:
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields.keys())
        vals = list(fields.values()) + [job_id]
        with self._lock, closing(self._conn()) as conn, conn:
            conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", vals)

    def is_cancelled(self, job_id: str) -> bool:
        ev = self._cancel_flags.get(job_id)
        return bool(ev and ev.is_set())

    def submit(
        self,
        kind: str,
        payload: Dict[str, Any],
        worker_fn: Callable[[Callable[[int, str], None], Callable[[], bool]], Dict[str, Any]],
    ) -> Dict[str, Any]:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        now = time.time()
        cancel_ev = threading.Event()
        self._cancel_flags[job_id] = cancel_ev
        with self._lock, closing(self._conn()) as conn, conn:
            conn.execute(
                "INSERT INTO jobs (id, kind, status, progress, message, payload_json, created_at, updated_at) VALUES (?, ?, 'queued', 0, 'Queued...', ?, ?, ?)",
                (job_id, kind, json.dumps(payload), now, now),
            )

        def _run() -> None:
            if cancel_ev.is_set():
                self._update(job_id, status="cancelled", message="Cancelled before start")
                return
            self._update(job_id, status="running", progress=5, message="Starting...")

            def report(pct: int, msg: str) -> None:
                if cancel_ev.is_set():
                    raise JobCancelled("Job cancelled by user.")
                self._update(job_id, progress=max(0, min(99, int(pct))), message=str(msg))

            try:
                res = worker_fn(report, cancel_ev.is_set)
                if cancel_ev.is_set():
                    self._update(job_id, status="cancelled", message="Cancelled by user")
                else:
                    self._update(job_id, status="done", progress=100, message="Completed", result_json=json.dumps(res))
            except JobCancelled:
                self._update(job_id, status="cancelled", message="Cancelled by user")
            except Exception as exc:
                self._update(job_id, status="failed", message=f"Error: {exc}", error=str(exc))

        self._pool.submit(_run)
        return self.get_job(job_id) or {"id": job_id, "status": "queued"}

    def cancel(self, job_id: str) -> Dict[str, Any]:
        ev = self._cancel_flags.get(job_id)
        if ev:
            ev.set()
        job = self.get_job(job_id)
        if job and job["status"] in ("queued", "running"):
            self._update(job_id, status="cancelled", message="Cancellation requested")
        return self.get_job(job_id) or {"id": job_id, "status": "cancelled"}

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with closing(self._conn()) as conn, conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        rj = d.pop("result_json", None)
        d["result"] = json.loads(rj) if rj else None
        return d

    def list_jobs(self, limit: int = 30) -> List[Dict[str, Any]]:
        with closing(self._conn()) as conn, conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
            rj = d.pop("result_json", None)
            d["result"] = json.loads(rj) if rj else None
            out.append(d)
        return out


GLOBAL_JOB_QUEUE = StudioJobQueue()
