"""In-process background job manager for whole-market trend scans.

Ensures at most one scan runs concurrently in a FastAPI worker thread, tracks
progress updates behind a mutex lock, and maps domain/unexpected exceptions into
client-readable failure states without blocking HTTP handlers.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from threading import Lock, Thread
from typing import Literal
from uuid import uuid4

from ..domain.models import DataProblem, UptrendConfig
from .scanner import scan

logger = logging.getLogger(__name__)


class ScanInProgress(Exception):
    """Raised when a caller tries to start a scan while one is already running."""


@dataclass(frozen=True)
class JobStatus:
    """Immutable snapshot of the active or most recently completed scan job."""

    id: str
    state: Literal["running", "complete", "failed"]
    progress: float
    message: str


class MarketScanJobs:
    """Coordinate single-flight execution of whole-market scans on a daemon thread."""

    def __init__(self, run_scan: Callable = scan):
        self._run_scan = run_scan
        self._lock = Lock()
        self._job: JobStatus | None = None

    def status(self) -> JobStatus | None:
        """Return the latest job status snapshot in a thread-safe manner."""
        with self._lock:
            return self._job

    def start(self, config: UptrendConfig) -> JobStatus:
        """Launch a new background scan or raise `ScanInProgress` if one is running."""
        with self._lock:
            if self._job is not None and self._job.state == "running":
                raise ScanInProgress
            job = JobStatus(uuid4().hex, "running", 0, "准备扫描")
            previous = self._job
            self._job = job
            try:
                Thread(target=self._run, args=(config, job), daemon=True).start()
            except RuntimeError:
                self._job = previous
                raise
            return job

    def _run(self, config: UptrendConfig, job: JobStatus) -> None:
        """Execute the scan worker and atomically publish progress and terminal state."""
        def report(progress: float, message: str) -> None:
            with self._lock:
                self._job = replace(job, progress=progress, message=message)

        try:
            # The scanner saves the result to SQLite before this job reports completion.
            result = self._run_scan(config, progress=report)
        except DataProblem as error:
            finished = replace(job, state="failed", message=str(error))
        except Exception:
            logger.exception("Whole-market scan failed")
            finished = replace(job, state="failed", message="扫描未完成，请检查行情来源后重试。")
        else:
            finished = replace(
                job, state="complete", progress=1, message=f"扫描完成，入选 {len(result.stocks)} 只"
            )
        with self._lock:
            self._job = finished
