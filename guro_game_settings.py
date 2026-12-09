"""Экономические настройки, которые админ может менять. Есть история изменений и границы значений."""
from guro_errors import GameError
from guro_game_data import COOLDOWN, DAILY_BASE
from guro_game_economy import now

# ключ: (минимум, максимум, значение по умолчанию, описание)
DEFS = {
    "mine_cooldown": (5, 600, COOLDOWN, "Интервал добычи в шахте, секунд"),
    "daily_base": (0, 100_000, DAILY_BASE, "Базовый ежедневный бонус, G (+50 за уровень)"),
}


def get(conn, key: str) -> int:
    low, high, default, _ = DEFS[key]
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    try:
        return int(row["value"]) if row else default
    except (TypeError, ValueError):
        return default


def validate(key: str, value: int) -> int:
    if key not in DEFS:
        raise GameError("Неизвестная настройка. Доступно: " + ", ".join(DEFS))
    low, high, _, _ = DEFS[key]
    if not low <= value <= high:
        raise GameError(f"Значение должно быть от {low} до {high}.")
    return value


def history(conn, limit: int = 10):
    return conn.execute("SELECT * FROM settings_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def apply(conn, admin_id: int, key: str, value: int, reason: str) -> int:
    """Применяет настройку (вызывается только админ-сервисом после проверки прав)."""
    validate(key, value)
    old = get(conn, key)
    t = now()
    conn.execute(
        "INSERT INTO settings(key,value,updated_by,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
        (key, str(value), admin_id, t),
    )
    conn.execute(
        "INSERT INTO settings_history(key,old_value,new_value,admin_id,reason,created_at) VALUES(?,?,?,?,?,?)",
        (key, str(old), str(value), admin_id, reason, t),
    )
    return old
