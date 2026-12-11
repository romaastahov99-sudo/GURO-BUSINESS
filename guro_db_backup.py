"""Резервные копии SQLite через официальный backup API (безопасно при работающей базе)."""
import glob
import logging
import os
import sqlite3
from datetime import datetime

log = logging.getLogger(__name__)


def backup_file(db_path: str, dest_dir: str, tag: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst_path = os.path.join(dest_dir, f"guro-{stamp}-{tag}.db")
    src = sqlite3.connect(db_path, timeout=15)
    try:
        dst = sqlite3.connect(dst_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    log.info("Резервная копия создана: %s", dst_path)
    return dst_path


def rotate(dest_dir: str, tag: str, keep: int) -> None:
    files = sorted(glob.glob(os.path.join(dest_dir, f"guro-*-{tag}.db")))
    for old in files[:-keep] if keep > 0 else []:
        try:
            os.remove(old)
        except OSError:
            log.warning("Не удалось удалить старую копию %s", old)


# ---------- проверка и внешняя копия ----------
import gzip
import hashlib
import shutil

_REQUIRED_TABLES = ("users", "inventory", "businesses")


def read_summary(path: str) -> dict:
    """Читает копию только на чтение и проверяет её. Бросает ValueError, если файл не годится."""
    if not os.path.isfile(path) or os.path.getsize(path) < 1024:
        raise ValueError("Файл слишком мал или не найден.")
    with open(path, "rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError("Это не файл базы SQLite.")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        try:
            check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        except sqlite3.DatabaseError as e:
            raise ValueError(f"База повреждена: {e}")
        if check != "ok":
            raise ValueError(f"Проверка целостности не пройдена: {check}")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = [t for t in _REQUIRED_TABLES if t not in tables]
        if missing:
            raise ValueError("Это не база GURO BUSINESS (нет таблиц: " + ", ".join(missing) + ").")
        players, money = conn.execute("SELECT COUNT(*), COALESCE(SUM(balance+bank),0) FROM users").fetchone()
        return {
            "schema": conn.execute("PRAGMA user_version").fetchone()[0],
            "players": players,
            "money": money,
            "businesses": conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0],
            "cars": conn.execute("SELECT COUNT(*) FROM cars").fetchone()[0] if "cars" in tables else 0,
            "items": conn.execute("SELECT COALESCE(SUM(amount),0) FROM inventory").fetchone()[0],
            "size": os.path.getsize(path),
        }
    finally:
        conn.close()


def backup_verified(db_path: str, dest_dir: str, tag: str) -> tuple:
    """Создаёт копию и сразу проверяет её (целостность + совпадение числа игроков). Возвращает (путь, сводка)."""
    path = backup_file(db_path, dest_dir, tag)
    summary = read_summary(path)
    live = sqlite3.connect(db_path, timeout=15)
    try:
        live_players = live.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        live.close()
    if summary["players"] > live_players:
        raise ValueError("Копия содержит больше игроков, чем база — проверка не пройдена.")
    return path, summary


def gzip_copy(path: str) -> tuple:
    """Сжимает копию рядом с оригиналом. Возвращает (путь .gz, sha256 исходного файла)."""
    sha = hashlib.sha256()
    out = path + ".gz"
    with open(path, "rb") as src, gzip.open(out, "wb", compresslevel=6) as dst:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            sha.update(chunk)
            dst.write(chunk)
    return out, sha.hexdigest()


def gunzip_to(path_gz: str, dest: str) -> str:
    with gzip.open(path_gz, "rb") as src, open(dest, "wb") as dst:
        shutil.copyfileobj(src, dst)
    return dest


def list_backups(dest_dir: str):
    return sorted(glob.glob(os.path.join(dest_dir, "guro-*.db")), reverse=True)
