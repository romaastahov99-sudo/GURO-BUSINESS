import guro_game_vip as vip
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_progression as progression
import guro_game_settings as settings
from guro_game_data import DAILY_PER_LEVEL, XP_DAILY
from guro_game_economy import add_money, require_user


def claim_daily(conn, uid: int, today: str, events=None) -> int:
    user = require_user(conn, uid)
    reward = settings.get(conn, "daily_base") + user["level"] * DAILY_PER_LEVEL
    reward = reward * (100 + vip.perks(vip.level_of(conn, uid))["daily"]) // 100
    cur = conn.execute(
        "UPDATE users SET last_daily=? WHERE user_id=? AND (last_daily IS NULL OR last_daily<>?)",
        (today, uid, today),
    )
    if cur.rowcount != 1:
        raise GameError("Ежедневный бонус уже получен сегодня.")
    add_money(conn, uid, reward, "daily_bonus")
    counters.bump(conn, uid, "daily_claimed")
    progression.add_xp(conn, uid, XP_DAILY, events)
    return reward
