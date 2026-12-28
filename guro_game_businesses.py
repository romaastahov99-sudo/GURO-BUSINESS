import logging

import guro_game_vip as vip
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_progression as progression
from guro_game_data import BASE_BUSINESS_LIMIT, BUSINESSES, INCOME_CYCLE, INCOME_MAX_CYCLES, XP_BUY_MIN, XP_COLLECT
from guro_game_economy import add_money, now, require_user, spend_money

log = logging.getLogger(__name__)


def owned(conn, uid: int):
    return conn.execute(
        "SELECT id,name,level,last_claim FROM businesses WHERE user_id=? ORDER BY id", (uid,)
    ).fetchall()


def _cycles(last_claim: int, t: int) -> int:
    return min(INCOME_MAX_CYCLES, max(0, (t - (last_claim or 0)) // INCOME_CYCLE))


def summary(conn, uid: int, t=None):
    """Имущество игрока, сгруппированное по названию: количество, доход в час, накоплено."""
    t = now() if t is None else t
    groups = {}
    for row in owned(conn, uid):
        spec = BUSINESSES.get(row["name"])
        per_hour = spec["income"] * row["level"] if spec else 0
        g = groups.setdefault(
            row["name"], {"name": row["name"], "count": 0, "levels": [], "per_hour": 0, "pending": 0}
        )
        g["count"] += 1
        g["levels"].append(row["level"])
        g["per_hour"] += per_hour
        g["pending"] += per_hour * _cycles(row["last_claim"], t)
    return list(groups.values())


def buy(conn, uid: int, name: str, events=None) -> int:
    spec = BUSINESSES.get(name)
    if spec is None:
        raise GameError("Такого предприятия нет.")
    require_user(conn, uid)
    limit = BASE_BUSINESS_LIMIT + vip.perks(vip.level_of(conn, uid))["slots"]
    if conn.execute("SELECT COUNT(*) FROM businesses WHERE user_id=?", (uid,)).fetchone()[0] >= limit:
        raise GameError(f"Достигнут лимит предприятий: {limit}. Увеличить можно с VIP (/vipshop).")
    spend_money(conn, uid, spec["price"], f"buy_business:{name}")
    cur = conn.execute(
        "INSERT INTO businesses(user_id,name,level,last_claim) VALUES(?,?,1,?)", (uid, name, now())
    )
    counters.bump(conn, uid, "business_bought")
    progression.add_xp(conn, uid, max(XP_BUY_MIN, spec["price"] // 100), events)
    return cur.lastrowid


def collect(conn, uid: int, t=None, events=None) -> int:
    """Собирает накопленный доход. Каждое предприятие закрывается условным UPDATE."""
    t = now() if t is None else t
    require_user(conn, uid)
    total = 0
    for row in owned(conn, uid):
        spec = BUSINESSES.get(row["name"])
        if spec is None:
            log.warning("Неизвестное предприятие %r у игрока %s пропущено", row["name"], uid)
            continue
        cycles = _cycles(row["last_claim"], t)
        if not cycles:
            continue
        cur = conn.execute(
            "UPDATE businesses SET last_claim=? WHERE id=? AND user_id=? AND last_claim IS ?",
            ((row["last_claim"] or 0) + cycles * INCOME_CYCLE, row["id"], uid, row["last_claim"]),
        )
        if cur.rowcount == 1:
            total += spec["income"] * row["level"] * cycles
    if total > 0:
        total = total * (100 + vip.perks(vip.level_of(conn, uid))["income"]) // 100
        add_money(conn, uid, total, "business_income")
        counters.bump(conn, uid, "income_collected", total)
        progression.add_xp(conn, uid, XP_COLLECT, events)
    return total
