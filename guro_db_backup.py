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
