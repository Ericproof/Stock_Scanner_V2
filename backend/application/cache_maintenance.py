"""Background scheduler that periodically prunes stale SQLite cache entries."""

import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path
from threading import Event, Thread

from ..data.cache import DEFAULT_CACHE, Cache, cleanup_interval_days
from ..domain.calendar import market_window

logger = logging.getLogger(__name__)


class CacheCleanupWorker:
    """Daemon thread that runs `Cache.cleanup_if_due` on a configured multi-day cadence."""

    def __init__(
        self,
        *,
        cache_dir: Path | str = DEFAULT_CACHE,
        interval_days: float | None = None,
        retention_days: float | None = None,
        check_interval_seconds: float = 3600,
        keep_as_of_fn: Callable[[], date] | None = None,
    ):
        self._cache_dir = Path(cache_dir)
        self._interval_days = interval_days
        self._retention_days = retention_days
        self._check_interval_seconds = max(0.05, float(check_interval_seconds))
        self._keep_as_of_fn = keep_as_of_fn or (lambda: market_window().as_of)
        self._stop_event = Event()
        self._thread: Thread | None = None

    def _effective_interval_days(self) -> float:
        return cleanup_interval_days() if self._interval_days is None else float(self._interval_days)

    def start(self) -> None:
        """Start the background cleanup loop if automatic cleanup is enabled."""
        if self._effective_interval_days() <= 0:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._loop, name="cache-cleanup", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the background loop to stop and wait briefly for exit."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    def run_once(self) -> dict | None:
        """Execute a single due-check and cleanup pass, logging any failure safely."""
        interval = self._effective_interval_days()
        if interval <= 0:
            return None
        try:
            cache = Cache(self._cache_dir)
            if cache.next_cleanup_delay(interval_days=interval) != 0.0:
                return None
            keep_as_of = self._keep_as_of_fn()
            outcome = cache.cleanup_if_due(
                interval_days=interval,
                retention_days=self._retention_days,
                keep_as_of=keep_as_of,
            )
            if outcome is not None:
                logger.info(
                    "SQLite cache cleanup complete: deleted=%d vacuumed=%s keep_as_of=%s",
                    outcome["deleted"],
                    outcome["vacuumed"],
                    keep_as_of,
                )
            return outcome
        except Exception:
            logger.exception("SQLite cache cleanup failed")
            return None

    def _next_wait_seconds(self) -> float:
        interval = self._effective_interval_days()
        if interval <= 0:
            return self._check_interval_seconds
        try:
            delay = Cache(self._cache_dir).next_cleanup_delay(interval_days=interval)
        except Exception:
            logger.exception("Failed to read next SQLite cache cleanup schedule")
            return self._check_interval_seconds
        if delay is None:
            return self._check_interval_seconds
        return max(0.05, min(delay, self._check_interval_seconds))

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self.run_once()
            if self._stop_event.wait(self._next_wait_seconds()):
                break
