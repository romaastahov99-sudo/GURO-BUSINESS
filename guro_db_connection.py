"""Одно соединение SQLite + одна блокировка.

Все игровые операции выполняются как атомарные транзакции (BEGIN IMMEDIATE ... COMMIT)
внутри одного процесса, поэтому гонки вида «проверил баланс -> списал» невозможны.
Блокирующие вызовы sqlite3 уходят в поток через asyncio.to_thread и не тормозят бота.
"""
import asyncio
import logging
import os
import shutil
import sqlite3
import threading

import guro_db_migrations as _migrations
from guro_db_backup import backup_file, read_summary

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

    # ---------- восстановление ----------
    def restore_from(self, candidate_path: str, backup_dir: str):
        """Заменяет живую базу копией. Порядок: проверка копии → страховочная копия текущей базы →
        замена файла → миграции. Если что-то пошло не так, текущая база возвращается из страховочной копии.
        Возвращает (сводка восстановленной базы, путь страховочной копии)."""
        info = read_summary(candidate_path)
        if info["schema"] > _migrations.LATEST:
            raise ValueError(f"Копия сделана более новой версией бота (схема {info['schema']}, у этой {_migrations.LATEST}).")
        with self._lock:
            safety = backup_file(self.path, backup_dir, "prerestore")
            self._conn.close()
            self._conn = None
            try:
                tmp = self.path + ".restore.tmp"
                shutil.copyfile(candidate_path, tmp)
                for suffix in ("-wal", "-shm"):
                    if os.path.exists(self.path + suffix):
                        os.remove(self.path + suffix)
                os.replace(tmp, self.path)
                _migrations.migrate(self.path, backup_dir)
            except BaseException:
                log.exception("Восстановление не удалось, возвращаю прежнюю базу")
                for suffix in ("-wal", "-shm"):
                    if os.path.exists(self.path + suffix):
                        os.remove(self.path + suffix)
                shutil.copyfile(safety, self.path)
                raise
            finally:
                self.open()
        return info, safety

    # ---------- служебные сведения ----------
    def meta_get(self, key: str):
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return row[0] if row else None

    def meta_set(self, key: str, value) -> None:
        with self._lock:
            self._conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
