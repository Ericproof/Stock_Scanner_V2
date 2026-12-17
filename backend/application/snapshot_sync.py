"""Background scheduler that automatically caches EOD TradingView snapshots after US market close."""

import logging
import os
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread

from ..data.cache import DEFAULT_CACHE, Cache
from ..data.providers import BENCHMARK_VERSION, SNAPSHOT_VERSION, TradingViewProvider
from ..domain.calendar import MarketWindow, market_window
from ..domain.market_lights import SPY_TICKER

logger = logging.getLogger(__name__)


def snapshot_sync_enabled() -> bool:
    """Return True unless `STOCK_SCANNER_AUTO_SYNC_SNAPSHOT` explicitly disables background syncing."""
    raw = os.environ.get("STOCK_SCANNER_AUTO_SYNC_SNAPSHOT", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


class SnapshotSyncWorker:
    """Daemon thread that prefetches the latest completed EOD snapshot when `can_refresh` is True."""

    def __init__(
        self,
        *,
        cache_dir: Path | str = DEFAULT_CACHE,
        enabled: bool | None = None,
        check_interval_seconds: float = 1800,
        retry_interval_seconds: float = 300,
        window_fn: Callable[[], MarketWindow] | None = None,
        provider_factory: Callable[[Cache], TradingViewProvider] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self._cache_dir = Path(cache_dir)
        self._enabled = enabled
        self._check_interval_seconds = max(0.05, float(check_interval_seconds))
        self._retry_interval_seconds = max(0.05, float(retry_interval_seconds))
        self._window_fn = window_fn or market_window
        self._provider_factory = provider_factory or TradingViewProvider
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._stop_event = Event()
        self._thread: Thread | None = None

    def _is_enabled(self) -> bool:
        return snapshot_sync_enabled() if self._enabled is None else bool(self._enabled)

    def start(self) -> None:
        """Start the background snapshot sync loop if enabled."""
        if not self._is_enabled():
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._loop, name="snapshot-sync", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the background loop to stop and wait briefly for exit."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    def run_once(self) -> bool:
        """Fetch and cache the target EOD snapshot + SPY benchmark when safe and missing."""
        if not self._is_enabled():
            return False
        try:
            window = self._window_fn()
            if not window.can_refresh:
                return False
            cache = Cache(self._cache_dir)
            snapshot_key = f"{SNAPSHOT_VERSION}:{window.as_of}"
            benchmark_key = f"{BENCHMARK_VERSION}:{window.as_of}:{SPY_TICKER}"
            has_snapshot = cache.get(snapshot_key) is not None
            has_benchmark = cache.get(benchmark_key) is not None
            if has_snapshot and has_benchmark:
                return False
            provider = self._provider_factory(cache)
            if not has_snapshot:
                _, meta = provider.fetch(window, lambda *_: None, require_performance=True)
                logger.info(
                    "Background EOD snapshot synced: as_of=%s cached=%s calls=%s",
                    window.as_of,
                    meta.get("snapshot_cached"),
                    meta.get("snapshot_calls"),
                )
            if not has_benchmark:
                provider.fetch_benchmark(window)
            return True
        except Exception:
            logger.exception("Background EOD snapshot sync failed")
            return False

    def _next_wait_seconds(self) -> float:
        try:
            window = self._window_fn()
            if window.can_refresh:
                cache = Cache(self._cache_dir)
                if cache.get(f"{SNAPSHOT_VERSION}:{window.as_of}") is None:
                    return self._retry_interval_seconds
            if window.next_ready is not None:
                delta = (window.next_ready - self._now_fn()).total_seconds() + 5.0
                if delta > 0:
                    return max(0.05, min(delta, self._check_interval_seconds))
        except Exception:
            logger.exception("Failed to compute next EOD snapshot sync delay")
        return self._check_interval_seconds

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self.run_once()
            if self._stop_event.wait(self._next_wait_seconds()):
                break
