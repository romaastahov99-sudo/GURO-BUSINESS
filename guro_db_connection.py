"""Одно соединение SQLite + одна блокировка.

Все игровые операции выполняются как атомарные транзакции (BEGIN IMMEDIATE ... COMMIT)
внутри одного процесса, поэтому гонки вида «проверил баланс -> списал» невозможны.
Блокирующие вызовы sqlite3 уходят в поток через asyncio.to_thread и не тормозят бота.
"""
import asyncio
import logging
import os
import sqlite3
import threading

log = logging.getLogger(__name__)


class Database:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._conn = None

    def open(self) -> None:
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=15)
        conn.row_factory = sqlite3.Row
        # lower() в SQLite понимает только латиницу; для поиска по русским именам нужна своя функция
        conn.create_function("ulower", 1, lambda s: s.lower() if isinstance(s, str) else s, deterministic=True)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        self._conn = conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def tx_sync(self, fn, *args, **kwargs):
        """Выполнить fn(conn, ...) в одной транзакции. Любое исключение = откат."""
        with self._lock:
            conn = self._conn
            conn.execute("BEGIN IMMEDIATE")
            try:
                result = fn(conn, *args, **kwargs)
                conn.execute("COMMIT")
                return result
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def read_sync(self, fn, *args, **kwargs):
        with self._lock:
            return fn(self._conn, *args, **kwargs)

    async def tx(self, fn, *args, **kwargs):
        return await asyncio.to_thread(self.tx_sync, fn, *args, **kwargs)

    async def read(self, fn, *args, **kwargs):
        return await asyncio.to_thread(self.read_sync, fn, *args, **kwargs)
