"""Подготовка базы к работе — без Telegram и aiohttp, поэтому проверяется тестами."""
import logging
import os
import time
from dataclasses import dataclass

import guro_admin_perms as perms
from guro_db_package import Database
from guro_db_migrations import migrate
import guro_game_assets as assets
import guro_game_cars as cars
import guro_game_catalog as catalog
import guro_game_contracts as contracts
import guro_game_credits as credits
import guro_game_cases as cases

log = logging.getLogger("guro.boot")


@dataclass
class BootInfo:
    schema: int
    players: int
    fresh_database: bool       # база создана только что (файла раньше не было / не было игроков и отметки первого запуска)
    path: str
    size: int
    first_boot_at: int


def prepare(settings) -> tuple:
    """1) миграции с копией перед ними, 2) рабочее соединение, 3) права и каталоги. Данные игроков не удаляются."""
    existed = os.path.exists(settings.db_path) and os.path.getsize(settings.db_path) > 0
    schema = migrate(settings.db_path, settings.backup_dir, settings.backup_keep)
    db = Database(settings.db_path)
    db.open()
    perms.configure(settings.admin_ids)
    db.tx_sync(catalog.seed)
    db.tx_sync(cars.seed)
    db.tx_sync(assets.seed)
    db.tx_sync(contracts.seed)
    db.tx_sync(credits.seed_items)
    db.tx_sync(cases.seed_items)
    players = db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    marker = db.meta_get("first_boot_at")
    fresh = marker is None and not existed
    if marker is None:
        db.meta_set("first_boot_at", int(time.time()))
        marker = db.meta_get("first_boot_at")
    info = BootInfo(schema, players, fresh, settings.db_path, os.path.getsize(settings.db_path), int(marker))
    log.info("База: %s · схема v%s · игроков: %s · %s", info.path, info.schema, info.players,
             "НОВАЯ пустая база" if fresh else "существующая")
    return db, info
