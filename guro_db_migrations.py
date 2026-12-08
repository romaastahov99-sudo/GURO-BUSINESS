"""Версионированные миграции (PRAGMA user_version).

Правила:
  * миграции только добавляют (таблицы, индексы, триггеры) — данные игроков не трогаются;
  * перед первой применяемой миграцией на существующей базе делается резервная копия;
  * каждая миграция выполняется в транзакции: при ошибке откат, версия не повышается.
"""
import logging
import os
import sqlite3

from guro_db_backup import backup_file, rotate

log = logging.getLogger(__name__)

# v1: схема исходной версии 0.3 (main.py). IF NOT EXISTS — старая база принимается как есть.
V1_BASELINE = """
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
    balance INTEGER NOT NULL DEFAULT 1000, bank INTEGER NOT NULL DEFAULT 0,
    xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 1,
    city TEXT NOT NULL DEFAULT 'Москва', last_mine INTEGER NOT NULL DEFAULT 0,
    last_daily TEXT, vip INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory(
    user_id INTEGER, item TEXT, amount INTEGER DEFAULT 0,
    PRIMARY KEY(user_id,item)
);
CREATE TABLE IF NOT EXISTS businesses(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
    level INTEGER DEFAULT 1, last_claim INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit(
    id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, target_id INTEGER,
    action TEXT, amount INTEGER, created_at TEXT
);
"""

# v2: журнал денежных операций, индексы, защита от отрицательных значений на уровне БД.
V2_LEDGER_GUARDS = """
CREATE TABLE IF NOT EXISTS ledger(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    delta INTEGER NOT NULL,
    balance_after INTEGER,
    reason TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger(user_id, id);
CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC);
CREATE INDEX IF NOT EXISTS idx_businesses_user ON businesses(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit(target_id);

CREATE TRIGGER IF NOT EXISTS trg_users_nonneg_upd BEFORE UPDATE ON users
WHEN NEW.balance < 0 OR NEW.bank < 0 OR NEW.xp < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;

CREATE TRIGGER IF NOT EXISTS trg_users_nonneg_ins BEFORE INSERT ON users
WHEN NEW.balance < 0 OR NEW.bank < 0 OR NEW.xp < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;

CREATE TRIGGER IF NOT EXISTS trg_inventory_nonneg_upd BEFORE UPDATE ON inventory
WHEN NEW.amount < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;

CREATE TRIGGER IF NOT EXISTS trg_inventory_nonneg_ins BEFORE INSERT ON inventory
WHEN NEW.amount < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;
"""

V3_STATS = """
CREATE TABLE IF NOT EXISTS player_stats(
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, key)
);
CREATE INDEX IF NOT EXISTS idx_pstats_key ON player_stats(key, value DESC);
"""

V4_BANK = """
CREATE TABLE IF NOT EXISTS deposits(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    principal INTEGER NOT NULL CHECK(principal > 0),
    interest INTEGER NOT NULL CHECK(interest >= 0),
    opened_at INTEGER NOT NULL,
    matures_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    closed_at INTEGER,
    payout INTEGER
);
CREATE INDEX IF NOT EXISTS idx_deposits_user ON deposits(user_id, status);

CREATE TABLE IF NOT EXISTS loans(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    principal INTEGER NOT NULL CHECK(principal > 0),
    interest INTEGER NOT NULL CHECK(interest >= 0),
    late_fee INTEGER NOT NULL DEFAULT 0,
    repaid INTEGER NOT NULL DEFAULT 0,
    taken_at INTEGER NOT NULL,
    due_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_loans_user ON loans(user_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_loans_one_active ON loans(user_id) WHERE status IN ('active','overdue');
"""

MIGRATIONS = [
    (1, "baseline_v0_3", V1_BASELINE),
    (2, "ledger_indexes_guards", V2_LEDGER_GUARDS),
    (3, "player_stats", V3_STATS),
    (4, "bank_deposits_loans", V4_BANK),
]
LATEST = MIGRATIONS[-1][0]


def get_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _has_user_data(db_path: str) -> bool:
    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return False
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        return row is not None
    finally:
        conn.close()


def migrate(db_path: str, backup_dir: str, backup_keep: int = 7) -> int:
    """Приводит базу к последней версии. Возвращает итоговую версию."""
    folder = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(folder, exist_ok=True)

    probe = sqlite3.connect(db_path)
    try:
        current = get_version(probe)
    finally:
        probe.close()
    if current >= LATEST:
        return current

    if _has_user_data(db_path):
        backup_file(db_path, backup_dir, f"premigrate-v{current}")
        rotate(backup_dir, f"premigrate-v{current}", max(backup_keep, 3))

    conn = sqlite3.connect(db_path, isolation_level=None, timeout=15)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        for version, name, sql in MIGRATIONS:
            if version <= current:
                continue
            log.info("Применяю миграцию %s: %s", version, name)
            script = f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version={version};\nCOMMIT;"
            try:
                conn.executescript(script)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                log.exception("Миграция %s не применена, откат", version)
                raise
        return get_version(conn)
    finally:
        conn.close()
