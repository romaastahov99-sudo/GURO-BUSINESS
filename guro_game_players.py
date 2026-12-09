import guro_game_businesses as businesses
import guro_game_counters as counters
import guro_game_levels as levels
import guro_game_penalties as penalties
import guro_game_stats as rankings
from guro_game_data import BUSINESSES, REFERRAL_INVITER, REFERRAL_NEW
from guro_game_economy import add_money, get_user, now, require_user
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


def profile(conn, uid: int) -> dict:
    user = require_user(conn, uid)
    owned = businesses.summary(conn, uid)
    assets = sum(BUSINESSES[g["name"]]["price"] * g["count"] for g in owned if g["name"] in BUSINESSES)
    return {
        "user": user,
        "owned": owned,
        "stats": counters.all_stats(conn, uid),
        "assets": assets,
        "net_worth": user["balance"] + user["bank"] + assets,
        "rank_money": rankings.rank_of(conn, uid, "money"),
        "title": levels.title_for_level(user["level"]),
        "progress": levels.progress(user["xp"], user["level"]),
    }


def find_by_username(conn, username: str):
    return conn.execute("SELECT * FROM users WHERE ulower(username)=ulower(?)", (username.lstrip('@'),)).fetchone()


def on_update(conn, uid: int, username: str, first_name: str):
    """Регистрация/обновление имени/отметка активности/проверка блокировки — одной транзакцией.
    Возвращает (is_new, активная блокировка или None)."""
    is_new = ensure_user(conn, uid, username, first_name)
    t = now()
    conn.execute("UPDATE users SET last_seen=? WHERE user_id=? AND last_seen<?", (t, uid, t - 60))
    return is_new, penalties.active_block(conn, uid, t)
