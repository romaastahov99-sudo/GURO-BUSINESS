import random

from guro_errors import GameError
import guro_game_counters as counters
import guro_game_inventory as inventory
import guro_game_progression as progression
from guro_game_data import COOLDOWN, MINE_XP, MINING
from guro_game_economy import get_user, now, require_user


def roll(rng=random):
    r = rng.random()
    acc = 0.0
    item, qty = MINING[-1][0], 1
    for name, chance, low, high in MINING:
        acc += chance
        if r <= acc:
            return name, rng.randint(low, high)
    return item, qty


def mine(conn, uid: int, rng=random, t=None, events=None):
    """Один заход в шахту. Кулдаун проверяется и ставится одним атомарным UPDATE."""
    t = now() if t is None else int(t)
    require_user(conn, uid)
    cur = conn.execute(
        "UPDATE users SET last_mine=? WHERE user_id=? AND last_mine<=?",
        (t, uid, t - COOLDOWN),
    )
    if cur.rowcount != 1:
        wait = COOLDOWN - (t - get_user(conn, uid)["last_mine"])
        raise GameError(f"Шахта восстановится через {max(1, wait)} сек.")
    item, qty = roll(rng)
    inventory.add_item(conn, uid, item, qty)
    counters.bump(conn, uid, "mined_total", qty)
    counters.bump(conn, uid, f"mined:{item}", qty)
    counters.bump(conn, uid, "mine_actions")
    progression.add_xp(conn, uid, MINE_XP, events)
    return item, qty
