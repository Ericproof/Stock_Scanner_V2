"""JSON/SQLite缓存，不反序列化可执行对象；写入与完整结果保存采用事务。"""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DEFAULT_CACHE = Path(os.environ.get("STOCK_SCANNER_CACHE_DIR", ".cache/stock_scanner"))


class Cache:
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
        connection = sqlite3.connect(self.database, timeout=30)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @contextmanager
    def lock(self, name):
        # 文件锁跨Streamlit会话和进程生效；Windows使用msvcrt，Mac/Linux使用flock。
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
        with self.connect() as connection:
            record = connection.execute("SELECT payload, written FROM entries WHERE key=?", (key,)).fetchone()
        if record is None or (max_age is not None and time.time() - record[1] > max_age):
            return None
        return json.loads(record[0])

    def put(self, key, payload):
        self.put_many({key: payload})

    def put_many(self, items):
        with self.connect() as connection:
            for key, payload in items.items():
                connection.execute(
                    "INSERT OR REPLACE INTO entries VALUES (?, ?, ?)",
                    (key, json.dumps(payload, ensure_ascii=False, allow_nan=False), time.time()),
                )

    def save_result(self, result):
        # 全市场、各板块及均线情形分别保存尝试/完整结果，互不覆盖。
        scope = getattr(result.config, "result_scope", result.config.mode)
        prefix = f"result:{scope}"
        updates = {f"{prefix}:attempt": result.payload()}
        if result.complete:
            updates[f"{prefix}:complete"] = result.payload()
        # 同一事务内更新，部分覆盖绝不覆盖最近完整结果。
        self.put_many(updates)
