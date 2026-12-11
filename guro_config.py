import os
from dataclasses import dataclass
from pathlib import Path

try:  # python-dotenv нужен только для локального запуска
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


@dataclass(frozen=True)
class Settings:
    token: str
    admin_ids: frozenset
    db_path: str
    backup_dir: str
    backup_keep: int
    backup_send_hours: int
    port: int          # 0 — веб-сервер состояния не запускается


def _parse_ids(raw: str) -> frozenset:
    cleaned = raw.replace(";", ",").replace(" ", ",")
    return frozenset(int(x) for x in cleaned.split(",") if x.strip().isdigit())


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def load_settings() -> Settings:
    if load_dotenv:
        load_dotenv()
    db_path = os.getenv("DB_PATH", "guro_business.db").strip() or "guro_business.db"
    backup_dir = os.getenv("BACKUP_DIR", "").strip() or str(Path(db_path).resolve().parent / "backups")
    return Settings(
        token=os.getenv("BOT_TOKEN", "").strip(),
        admin_ids=_parse_ids(os.getenv("ADMIN_IDS", "")),
        db_path=db_path,
        backup_dir=backup_dir,
        backup_keep=_int("BACKUP_KEEP", 7),
        backup_send_hours=_int("BACKUP_SEND_HOURS", 24),
        port=_int("PORT", _int("HEALTH_PORT", 0)),
    )
