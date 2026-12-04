from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Dict, Optional

from app.core.logging import logger
from app.database.session import SessionLocal
from app.models.db_models import AnalysisJob, ExportJob


class JobManager:
    """Thread-pool background worker manager with cooperative cancellation and crash recovery."""

    def __init__(self, max_workers: int = 3) -> None:
        self._max_workers = max_workers
        self._executor: Optional[ThreadPoolExecutor] = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="viralcut-worker"
        )
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def _ensure_executor(self) -> ThreadPoolExecutor:
        if self._executor is None or getattr(self._executor, "_shutdown", False):
            self._executor = ThreadPoolExecutor(
                max_workers=self._max_workers, thread_name_prefix="viralcut-worker"
            )
        return self._executor

    def submit(self, job_id: str, fn: Callable[[threading.Event], None]) -> None:
        cancel_event = threading.Event()
        with self._lock:
            self._cancel_flags[job_id] = cancel_event
            executor = self._ensure_executor()

        def _runner() -> None:
            try:
                fn(cancel_event)
            except Exception as exc:
                logger.exception("Unhandled error in background job %s: %s", job_id, exc)
            finally:
                with self._lock:
                    self._cancel_flags.pop(job_id, None)

        executor.submit(_runner)

    def request_cancel(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(job_id)
            if ev is not None:
                ev.set()
                return True
        return False

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(job_id)
            return bool(ev and ev.is_set())

    def recover_interrupted_jobs(self) -> int:
        """Mark interrupted jobs left in running/processing state after an unexpected shutdown."""
        recovered = 0
        now = datetime.now(timezone.utc)
        with SessionLocal() as db:
            running_analyses = (
                db.query(AnalysisJob)
                .filter(AnalysisJob.status.in_(["running", "pending"]))
                .all()
            )
            for job in running_analyses:
                job.status = "failed"
                job.current_stage = "interrupted"
                job.error_message = "Job interrupted by application restart. You can re-run analysis safely."
                job.completed_at = now
                if job.video:
                    job.video.processing_status = "failed"
                recovered += 1

            running_exports = (
                db.query(ExportJob)
                .filter(ExportJob.status.in_(["processing", "rendering"]))
                .all()
            )
            for exp in running_exports:
                exp.status = "failed"
                exp.error_message = "Export interrupted by application restart. Click Retry to resume."
                exp.completed_at = now
                recovered += 1

            if recovered:
                db.commit()
                logger.warning("Recovered %d interrupted background job(s) from previous session", recovered)
        return recovered

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._cancel_flags.values():
                ev.set()
            if self._executor is not None:
                self._executor.shutdown(wait=False)
                self._executor = None


job_manager = JobManager()
