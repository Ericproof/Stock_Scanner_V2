"""SQLite-backed JSON key-value cache and cross-process file lock manager.

Stores market snapshots, daily OHLCV bars, and scan results as strict JSON
(rejecting NaN/Infinity and avoiding unsafe object deserialization). Updates use
SQLite WAL mode and atomic transactions so partial scans never overwrite the
latest complete scan result.
"""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DEFAULT_CACHE = Path(os.environ.get("STOCK_SCANNER_CACHE_DIR", ".cache/stock_scanner"))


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
