from guro_errors import GameError
import guro_game_businesses as businesses
from guro_game_data import REFERRAL_INVITER, REFERRAL_NEW, XP_PER_LEVEL
from guro_game_economy import add_money, get_user, now, require_user  # noqa: F401
from datetime import datetime


def ensure_user(conn, uid: int, username: str, first_name: str) -> bool:
    """Создаёт игрока, если его нет (без дублей). True — игрок только что создан."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO users(user_id,username,first_name,created_at) VALUES(?,?,?,?)",
        (uid, username, first_name, datetime.now().isoformat()),
    )
    if cur.rowcount == 1:
        return True
    conn.execute(
        "UPDATE users SET username=?, first_name=? WHERE user_id=? "
        "AND (username IS NOT ? OR first_name IS NOT ?)",
        (username, first_name, uid, username, first_name),
    )
    return False


def apply_referral(conn, uid: int, ref: int) -> bool:
    """Бонус за приглашение — только для нового игрока и только реальному пригласившему."""
    if not ref or ref == uid or get_user(conn, ref) is None:
        return False
    add_money(conn, ref, REFERRAL_INVITER, f"referral_inviter:{uid}")
    add_money(conn, uid, REFERRAL_NEW, f"referral_new:{ref}")
    return True


def add_xp(conn, uid: int, amount: int) -> None:
    if amount <= 0:
        raise ValueError("xp must be positive")
    # Правая часть выражений в UPDATE использует старые значения колонок.
    cur = conn.execute(
        "UPDATE users SET xp=xp+?, level=1+((xp+?)/?) WHERE user_id=?",
        (amount, amount, XP_PER_LEVEL, uid),
    )
    if cur.rowcount != 1:
        raise GameError("Профиль не найден. Отправь /start.")


def profile(conn, uid: int):
    user = require_user(conn, uid)
    return user, businesses.summary(conn, uid)
