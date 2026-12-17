"""SQLite-backed JSON key-value cache and cross-process file lock manager.

Stores market snapshots, daily OHLCV bars, and scan results as strict JSON
(rejecting NaN/Infinity and avoiding unsafe object deserialization). Updates use
SQLite WAL mode and atomic transactions so partial scans never overwrite the
latest complete scan result.
"""

import hashlib
import json
import math
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DEFAULT_CACHE = Path(os.environ.get("STOCK_SCANNER_CACHE_DIR", ".cache/stock_scanner"))
DEFAULT_CLEANUP_INTERVAL_DAYS = 5
DEFAULT_RETENTION_DAYS = 5
CLEANUP_META_KEY = "cache:meta:last_cleanup_at"
SECONDS_PER_DAY = 86_400
FAILED_COOLDOWN_SECONDS = 300
_DATED_KEY_RE = re.compile(r":(\d{4}-\d{2}-\d{2})(?::|$)")


def _env_days(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return float(default)
    try:
        value = float(raw)
    except ValueError:
        return float(default)
    return value if math.isfinite(value) else float(default)


def cleanup_interval_days() -> float:
    """Return the configured SQLite cache cleanup interval in days (<= 0 disables cleanup)."""
    return _env_days("STOCK_SCANNER_CACHE_CLEANUP_DAYS", DEFAULT_CLEANUP_INTERVAL_DAYS)


def cache_retention_days() -> float:
    """Return how many recent days of non-result SQLite cache entries to keep."""
    return max(0.0, _env_days("STOCK_SCANNER_CACHE_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))


def _embedded_key_date(key: str) -> date | None:
    match = _DATED_KEY_RE.search(key)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


class Cache:
    """Persistent JSON cache backed by SQLite with per-resource file locks."""

    def __init__(self, directory=DEFAULT_CACHE):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.database = self.directory / "cache.sqlite3"
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS entries "
                "(key TEXT PRIMARY KEY, payload TEXT NOT NULL, written REAL NOT NULL)"
            )

    @contextmanager
    def connect(self):
        """Open a transactional SQLite connection and close it cleanly on exit."""
        connection = sqlite3.connect(self.database, timeout=30)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @contextmanager
    def lock(self, name):
        """Acquire an exclusive OS-level file lock keyed by `name` across processes."""
        # Serialize access across processes using the platform's file lock.
        path = self.directory / (hashlib.sha256(name.encode()).hexdigest() + ".lock")
        with path.open("a+b") as handle:
            if os.name == "nt":
                import msvcrt

                handle.write(b"0")
                handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if os.name == "nt":
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def list_dated_keys(self, prefix: str, *, before_or_on: date | None = None) -> list[tuple[date, str]]:
        """Return `(date, key)` pairs matching `prefix:*` sorted newest-first."""
        with self.connect() as connection:
            rows = connection.execute("SELECT key FROM entries WHERE key LIKE ?", (f"{prefix}:%",)).fetchall()
        matched: list[tuple[date, str]] = []
        for (key,) in rows:
            entry_date = _embedded_key_date(key)
            if entry_date is None:
                continue
            if before_or_on is not None and entry_date > before_or_on:
                continue
            matched.append((entry_date, key))
        matched.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return matched

    def get(self, key, max_age=None):
        """Fetch and parse a cached JSON payload, returning None if missing or expired."""
        with self.connect() as connection:
            record = connection.execute("SELECT payload, written FROM entries WHERE key=?", (key,)).fetchone()
        if record is None or (max_age is not None and time.time() - record[1] > max_age):
            return None
        return json.loads(record[0])

    def get_many(self, keys):
        """Fetch and parse multiple cached JSON payloads in chunked SQLite queries."""
        unique_keys = list(dict.fromkeys(keys))
        if not unique_keys:
            return {}
        results = {}
        with self.connect() as connection:
            for offset in range(0, len(unique_keys), 500):
                batch = unique_keys[offset : offset + 500]
                placeholders = ",".join("?" for _ in batch)
                rows = connection.execute(
                    f"SELECT key, payload FROM entries WHERE key IN ({placeholders})",
                    batch,
                ).fetchall()
                for key, payload in rows:
                    results[key] = json.loads(payload)
        return results

    def put(self, key, payload):
        """Store a single JSON-serializable value under `key`."""
        self.put_many({key: payload})

    def put_many(self, items):
        """Atomically upsert multiple key-value pairs in one SQLite transaction."""
        with self.connect() as connection:
            for key, payload in items.items():
                connection.execute(
                    "INSERT OR REPLACE INTO entries VALUES (?, ?, ?)",
                    (key, json.dumps(payload, ensure_ascii=False, allow_nan=False), time.time()),
                )

    def save_result(self, result):
        """Persist the latest scan attempt and, if complete, update the complete snapshot."""
        prefix = f"result:{result.config.result_scope}"
        updates = {f"{prefix}:attempt": result.payload()}
        if result.complete:
            updates[f"{prefix}:complete"] = result.payload()
        # Write both keys in one transaction so a partial scan never clobbers the last complete result.
        self.put_many(updates)

    def next_cleanup_delay(self, *, interval_days=None, now=None) -> float | None:
        """Return seconds until the next scheduled cleanup, 0.0 if due now, or None if disabled."""
        days = cleanup_interval_days() if interval_days is None else float(interval_days)
        if not math.isfinite(days) or days <= 0:
            return None
        current = time.time() if now is None else float(now)
        last_cleaned = self.get(CLEANUP_META_KEY)
        if not isinstance(last_cleaned, (int, float)) or not math.isfinite(last_cleaned):
            return 0.0
        return max(0.0, last_cleaned + days * SECONDS_PER_DAY - current)

    def _compact(self) -> None:
        """Reclaim freed SQLite pages and truncate the WAL file on disk."""
        connection = sqlite3.connect(self.database, timeout=30, isolation_level=None)
        try:
            connection.execute("VACUUM")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            connection.close()

    def _cleanup_unlocked(
        self,
        *,
        retention_days: float | None = None,
        keep_as_of: date | str | None = None,
        now: float | None = None,
    ) -> dict:
        current = time.time() if now is None else float(now)
        keep_days = cache_retention_days() if retention_days is None else max(0.0, float(retention_days))
        cutoff_ts = current - keep_days * SECONDS_PER_DAY
        ref_date = datetime.fromtimestamp(current, timezone.utc).date()
        cutoff_date = ref_date - timedelta(days=int(math.ceil(keep_days)))
        keep_day = date.fromisoformat(keep_as_of) if isinstance(keep_as_of, str) else keep_as_of

        stale_keys = []
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT key, written FROM entries "
                "WHERE key NOT LIKE 'result:%' AND key NOT LIKE 'cache:meta:%'"
            ).fetchall()
            latest_snapshot_date: date | None = None
            for key, _ in rows:
                if key.startswith("snapshot-rewrite-v1:"):
                    entry_date = _embedded_key_date(key)
                    if entry_date is not None and (latest_snapshot_date is None or entry_date > latest_snapshot_date):
                        latest_snapshot_date = entry_date
            for key, written in rows:
                entry_date = _embedded_key_date(key)
                if key.startswith("failed:"):
                    if written < current - FAILED_COOLDOWN_SECONDS or (
                        entry_date is not None and entry_date < cutoff_date
                    ):
                        stale_keys.append(key)
                    continue
                if keep_day is not None and entry_date == keep_day:
                    continue
                if (
                    latest_snapshot_date is not None
                    and entry_date == latest_snapshot_date
                    and (key.startswith("snapshot-rewrite-v1:") or key.startswith("benchmark-v1:"))
                ):
                    continue
                if written < cutoff_ts or (entry_date is not None and entry_date < cutoff_date):
                    stale_keys.append(key)

            for offset in range(0, len(stale_keys), 500):
                batch = stale_keys[offset : offset + 500]
                placeholders = ",".join("?" for _ in batch)
                connection.execute(f"DELETE FROM entries WHERE key IN ({placeholders})", batch)

            connection.execute(
                "INSERT OR REPLACE INTO entries VALUES (?, ?, ?)",
                (CLEANUP_META_KEY, json.dumps(current, allow_nan=False), current),
            )

        deleted = len(stale_keys)
        vacuumed = False
        if deleted > 0:
            self._compact()
            vacuumed = True

        return {"deleted": deleted, "vacuumed": vacuumed, "cleaned_at": current}

    def cleanup(
        self,
        *,
        retention_days: float | None = None,
        keep_as_of: date | str | None = None,
        now: float | None = None,
    ) -> dict:
        """Prune cache entries older than `retention_days` (default 5), keeping results and active session."""
        with self.lock("scan"), self.lock("source:tradingview"), self.lock("source:yahoo"):
            return self._cleanup_unlocked(retention_days=retention_days, keep_as_of=keep_as_of, now=now)

    def cleanup_if_due(
        self,
        *,
        interval_days: float | None = None,
        retention_days: float | None = None,
        keep_as_of: date | str | None = None,
        now: float | None = None,
    ) -> dict | None:
        """Run `cleanup` if at least `interval_days` (default 5) have elapsed since last cleanup."""
        current = time.time() if now is None else float(now)
        delay = self.next_cleanup_delay(interval_days=interval_days, now=current)
        if delay is None or delay > 0:
            return None
        with self.lock("scan"), self.lock("source:tradingview"), self.lock("source:yahoo"):
            delay = self.next_cleanup_delay(interval_days=interval_days, now=current)
            if delay is None or delay > 0:
                return None
            return self._cleanup_unlocked(retention_days=retention_days, keep_as_of=keep_as_of, now=current)
