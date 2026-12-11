"""Восстановление базы на сервере (бот должен быть ОСТАНОВЛЕН).
Использование: python scripts/restore_db.py ФАЙЛ_КОПИИ [--db путь_к_базе]
Копия проверяется; текущая база сохраняется рядом (guro-...-prerestore.db); недостающие миграции применяются автоматически."""
import argparse
import gzip
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from guro.db import Database
    from guro.db.backup import backup_file, read_summary
except ImportError:  # плоская сборка
    from guro_db_package import Database
    from guro_db_backup import backup_file, read_summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("backup")
    ap.add_argument("--db", default=os.getenv("DB_PATH", "guro_business.db"))
    args = ap.parse_args()
    src = args.backup
    tmp = None
    if src.endswith(".gz"):
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "restore.db")
        with gzip.open(src, "rb") as f, open(out, "wb") as o:
            shutil.copyfileobj(f, o)
        src = out
    try:
        info = read_summary(src)
    except ValueError as e:
        print("Файл не подходит:", e)
        return 1
    print(f"В копии: игроков {info['players']}, денег {info['money']}, схема v{info['schema']}")
    backup_dir = os.path.join(os.path.dirname(os.path.abspath(args.db)), "backups")
    if os.path.exists(args.db):
        db = Database(args.db)
        db.open()
        got, safety = db.restore_from(src, backup_dir)
        db.close()
        print("Готово. Прежняя база сохранена:", safety)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)
        shutil.copyfile(src, args.db)
        print("Готово: база создана из копии.")
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
