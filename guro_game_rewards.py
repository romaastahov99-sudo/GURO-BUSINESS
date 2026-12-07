from guro_errors import GameError
from guro_game_data import DAILY_BASE, DAILY_PER_LEVEL
from guro_game_economy import add_money, require_user


def claim_daily(conn, uid: int, today: str) -> int:
    user = require_user(conn, uid)
    reward = DAILY_BASE + user["level"] * DAILY_PER_LEVEL
    cur = conn.execute(
        "UPDATE users SET last_daily=? WHERE user_id=? AND (last_daily IS NULL OR last_daily<>?)",
        (today, uid, today),
    )
    if cur.rowcount != 1:
        raise GameError("Ежедневный бонус уже получен сегодня.")
    add_money(conn, uid, reward, "daily_bonus")
    return reward
