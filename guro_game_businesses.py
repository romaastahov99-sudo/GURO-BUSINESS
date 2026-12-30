import logging

import guro_game_vip as vip
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_progression as progression
from guro_game_data import BASE_BUSINESS_LIMIT, BRANCH_BONUS, BRANCH_MOVE_PCT, BUSINESSES, INCOME_CYCLE, INCOME_MAX_CYCLES, XP_BUY_MIN, XP_COLLECT
from guro_game_economy import add_money, now, require_user, spend_money

log = logging.getLogger(__name__)


def owned(conn, uid: int):
    return conn.execute(
        "SELECT id,name,level,last_claim,city FROM businesses WHERE user_id=? ORDER BY id", (uid,)
    ).fetchall()


def _cycles(last_claim: int, t: int) -> int:
    return min(INCOME_MAX_CYCLES, max(0, (t - (last_claim or 0)) // INCOME_CYCLE))


def city_bonus(city) -> int:
    """Бонус филиала в %. Предприятия без города (куплены до филиалов) считаются головными: 0%."""
    return BRANCH_BONUS.get(city, 0)


def hourly(name: str, level: int, city) -> int:
    spec = BUSINESSES.get(name)
    return spec["income"] * level * (100 + city_bonus(city)) // 100 if spec else 0


def branches(conn, uid: int):
    """[(город или None, количество, бонус %, доход в час)] — для показа игроку."""
    out = {}
    for row in owned(conn, uid):
        b = out.setdefault(row["city"], [row["city"], 0, city_bonus(row["city"]), 0])
        b[1] += 1
        b[3] += hourly(row["name"], row["level"], row["city"])
    return [tuple(v) for v in sorted(out.values(), key=lambda v: (-v[2], v[0] or ""))]


def movable(conn, uid: int):
    """Предприятия не в текущем городе игрока: их можно перенести сюда."""
    city = require_user(conn, uid)["city"]
    return [(r["id"], r["name"], r["city"], BUSINESSES[r["name"]]["price"] * BRANCH_MOVE_PCT // 100)
            for r in owned(conn, uid) if r["name"] in BUSINESSES and r["city"] != city]


def move_branch(conn, uid: int, business_id: int, t=None) -> int:
    """Переносит предприятие в город, где сейчас находится игрок. Накопленный доход сначала нужно собрать."""
    t = now() if t is None else t
    city = require_user(conn, uid)["city"]
    row = conn.execute("SELECT * FROM businesses WHERE id=? AND user_id=?", (business_id, uid)).fetchone()
    if row is None or row["name"] not in BUSINESSES:
        raise GameError("Предприятие не найдено.")
    if row["city"] == city:
        raise GameError("Это предприятие уже работает в этом городе.")
    if _cycles(row["last_claim"], t):
        raise GameError("Сначала собери накопленный доход, потом переноси филиал.")
    cost = BUSINESSES[row["name"]]["price"] * BRANCH_MOVE_PCT // 100
    spend_money(conn, uid, cost, f"move_business:{business_id}")
    conn.execute("UPDATE businesses SET city=? WHERE id=? AND user_id=?", (city, business_id, uid))
    return cost


def summary(conn, uid: int, t=None):
    """Имущество игрока, сгруппированное по названию: количество, доход в час, накоплено."""
    t = now() if t is None else t
    groups = {}
    for row in owned(conn, uid):
        spec = BUSINESSES.get(row["name"])
        per_hour = hourly(row["name"], row["level"], row["city"])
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
    home = require_user(conn, uid)["city"]
    limit = BASE_BUSINESS_LIMIT + vip.perks(vip.level_of(conn, uid))["slots"]
    if conn.execute("SELECT COUNT(*) FROM businesses WHERE user_id=?", (uid,)).fetchone()[0] >= limit:
        raise GameError(f"Достигнут лимит предприятий: {limit}. Увеличить можно с VIP (/vipshop).")
    spend_money(conn, uid, spec["price"], f"buy_business:{name}")
    cur = conn.execute(
        "INSERT INTO businesses(user_id,name,level,last_claim,city) VALUES(?,?,1,?,?)", (uid, name, now(), home)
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
            total += hourly(row["name"], row["level"], row["city"]) * cycles
    if total > 0:
        total = total * (100 + vip.perks(vip.level_of(conn, uid))["income"]) // 100
        add_money(conn, uid, total, "business_income")
        counters.bump(conn, uid, "income_collected", total)
        progression.add_xp(conn, uid, XP_COLLECT, events)
    return total
