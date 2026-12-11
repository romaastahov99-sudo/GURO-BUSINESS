from guro_errors import GameError
import guro_game_levels as levels
from guro_game_data import LEVEL_REWARD
from guro_game_economy import add_money, require_user


def add_xp(conn, uid: int, amount: int, events=None):
    """Начисляет XP. Уровень никогда не понижается. За новый уровень — награда деньгами.
    Если передан список events, в него добавляется LevelUp."""
    if amount <= 0:
        raise ValueError("xp must be positive")
    user = require_user(conn, uid)
    xp = user["xp"] + amount
    old = user["level"]
    new = max(old, levels.level_for_xp(xp))
    conn.execute("UPDATE users SET xp=?, level=? WHERE user_id=?", (xp, new, uid))
    if new <= old:
        return None
    reward = sum(LEVEL_REWARD * lvl for lvl in range(old + 1, new + 1))
    add_money(conn, uid, reward, f"level_reward:{new}")
    up = levels.LevelUp(old, new, reward, levels.title_for_level(new))
    if events is not None:
        events.append(up)
    return up
