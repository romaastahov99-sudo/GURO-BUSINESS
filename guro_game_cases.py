"""Кейсы. Только игровая валюта. Таблица шансов фиксирована в коде, показывается до открытия, открытия пишутся в журнал.
Случайность — secrets (криптографический генератор). Повторное нажатие той же кнопки отсекается по nonce."""
import secrets

from guro_errors import GameError
import guro_game_cars as cars
import guro_game_counters as counters
import guro_game_credits as credits
import guro_game_inventory as inventory
import guro_game_news as news
import guro_game_vip as vip
from guro_game_data import CASES, CASE_TOTAL
from guro_game_economy import add_money, now, require_user, spend_money

_RNG = secrets.SystemRandom()


def item_id(case_id: str) -> str:
    return f"case_{case_id}"


def seed_items(conn) -> None:
    for cid, (name, cur, price, limit, desc, table) in CASES.items():
        conn.execute("INSERT OR IGNORE INTO items(id,name,category,rarity,description,value,sellable,source,created_at) VALUES(?,?,'case','rare',?,0,0,?,?)",
                     (item_id(cid), name, desc, "Магазин кейсов, события", now()))


def require_case(case_id: str):
    spec = CASES.get(case_id)
    if spec is None:
        raise GameError("Такого кейса нет.")
    return spec


def chances(case_id: str):
    """Список (процент, тип, ссылка, количество) — ровно то, по чему разыгрывается награда."""
    return [(w * 100 / CASE_TOTAL, kind, ref, amount) for w, kind, ref, amount in require_case(case_id)[5]]


def buy(conn, uid: int, case_id: str) -> None:
    name, cur, price, limit, desc, table = require_case(case_id)
    require_user(conn, uid)
    if cur == "G":
        spend_money(conn, uid, price, f"case_buy:{case_id}")
    else:
        credits.adjust(conn, uid, -price, f"case_buy:{case_id}")
    inventory.add_item(conn, uid, item_id(case_id), 1, f"case_buy:{case_id}")


def opened_today(conn, uid: int, case_id: str, t: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM case_openings WHERE user_id=? AND case_id=? AND created_at>=?", (uid, case_id, t - 86400)).fetchone()[0]


def _pick(table, roll: int):
    acc = 0
    for row in table:
        acc += row[0]
        if roll < acc:
            return row
    return table[-1]


def open_case(conn, uid: int, case_id: str, nonce: str, t=None, roll=None) -> dict:
    t = now() if t is None else int(t)
    name, cur, price, limit, desc, table = require_case(case_id)
    require_user(conn, uid)
    if not nonce or len(nonce) > 32:
        raise GameError("Открой кейс ещё раз из меню.")
    if conn.execute("SELECT 1 FROM case_openings WHERE user_id=? AND nonce=?", (uid, nonce)).fetchone():
        raise GameError("Этот кейс уже открыт.")
    if opened_today(conn, uid, case_id, t) >= limit:
        raise GameError(f"Дневной лимит открытий этого кейса: {limit}.")
    inventory.take_item(conn, uid, item_id(case_id), 1, f"case_open:{case_id}")
    roll = _RNG.randrange(CASE_TOTAL) if roll is None else int(roll)
    weight, kind, ref, amount = _pick(table, roll)
    note, result = None, {"kind": kind, "ref": ref, "amount": amount, "chance": weight * 100 / CASE_TOTAL, "case": name}
    if kind == "money":
        add_money(conn, uid, amount, f"case_reward:{case_id}")
    elif kind == "credits":
        credits.adjust(conn, uid, amount, f"case_reward:{case_id}")
    elif kind == "item":
        inventory.add_item(conn, uid, ref, amount, f"case_reward:{case_id}")
    elif kind == "car":
        result["car_id"] = cars.mint(conn, ref, uid, f"Кейс «{name}»")
    elif kind == "vip":
        comp = vip.grant(conn, uid, amount, "case", t)
        if comp:
            note = f"компенсация {comp} кредитов"
            result["compensation"] = comp
    conn.execute("INSERT INTO case_openings(user_id,case_id,nonce,roll,reward_kind,reward_ref,reward_amount,note,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (uid, case_id, nonce, roll, kind, ref, amount, note, t))
    counters.bump(conn, uid, "cases_opened")
    if (kind == "vip" and amount == 6 and not note) or (kind == "money" and amount >= 1_000_000_000):
        who = conn.execute("SELECT first_name FROM users WHERE user_id=?", (uid,)).fetchone()[0] or "Игрок"
        prize = "Секретный VIP" if kind == "vip" else "1 000 000 000 G"
        news.publish(conn, "record", f"🎁 Редчайшая награда: {prize}", f"{who} получил {prize} из кейса «{name}».", "cases", f"case:{uid}:{nonce}", f"rarecase:{uid}:{nonce}")
    return result


def history(conn, uid: int, limit: int = 10):
    return conn.execute("SELECT * FROM case_openings WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()
