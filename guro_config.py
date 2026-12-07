import os
from dataclasses import dataclass
from pathlib import Path

try:  # python-dotenv нужен только для локального запуска
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

_NOT_PERSISTENT_MOUNTS = {"/", "/tmp", "/dev", "/proc", "/sys", "/run"}


@dataclass(frozen=True)
class Settings:
    token: str
    admin_ids: frozenset
    db_path: str
    backup_dir: str
    backup_keep: int
    port: int
    on_render: bool


def _parse_ids(raw: str) -> frozenset:
    cleaned = raw.replace(";", ",").replace(" ", ",")
    return frozenset(int(x) for x in cleaned.split(",") if x.strip().isdigit())


def is_on_mounted_volume(path: str) -> bool:
    """True, если файл лежит на смонтированном томе (например, Render Disk)."""
    try:
        for parent in Path(path).resolve().parents:
            if str(parent) in _NOT_PERSISTENT_MOUNTS:
                continue
            if os.path.ismount(parent):
                return True
    except OSError:
        pass
    return False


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
        backup_keep=int(os.getenv("BACKUP_KEEP", "7") or 7),
        port=int(os.getenv("PORT", "10000")),
        on_render=bool(os.getenv("RENDER")),
    )
