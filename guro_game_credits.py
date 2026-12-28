"""Кредиты — вторая игровая валюта. Каждое изменение пишется в неизменяемый credit_log."""
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_inventory as inventory
from guro_game_data import CERTIFICATES
from guro_game_economy import now, require_user


def balance(conn, uid: int) -> int:
    return require_user(conn, uid)["credits"]


def adjust(conn, uid: int, delta: int, reason: str, actor=None) -> int:
    delta = int(delta)
    if delta == 0:
        return balance(conn, uid)
    cur = conn.execute("UPDATE users SET credits=credits+? WHERE user_id=? AND credits+?>=0", (delta, uid, delta))
    if cur.rowcount != 1:
        have = balance(conn, uid)
        raise GameError(f"Не хватает кредитов: нужно {-delta}, есть {have}.")
    after = balance(conn, uid)
    conn.execute("INSERT INTO credit_log(user_id,delta,balance_after,reason,actor,created_at) VALUES(?,?,?,?,?,?)", (uid, delta, after, reason, actor, now()))
    return after


def history(conn, uid: int, limit: int = 10):
    return conn.execute("SELECT * FROM credit_log WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


def certificates_of(conn, uid: int):
    return [(cid, name, value, inventory.amount_of(conn, uid, cid)) for cid, (name, _, value, _) in CERTIFICATES.items()]


def exchange(conn, uid: int, cert_id: str, qty: int) -> int:
    """Обмен сертификатов на кредиты. Возвращает начисленное количество кредитов."""
    spec = CERTIFICATES.get(cert_id)
    if spec is None:
        raise GameError("Это не сертификат.")
    if qty <= 0:
        raise GameError("Количество должно быть положительным.")
    inventory.take_item(conn, uid, cert_id, qty, "cert_exchange")
    total = spec[2] * qty
    adjust(conn, uid, total, f"exchange:{cert_id}x{qty}")
    counters.bump(conn, uid, "certs_exchanged", qty)
    return total


def seed_items(conn) -> None:
    """Сертификаты в каталоге: можно передавать и выставлять на торги, NPC их не покупает."""
    for cid, (name, rarity, value, _) in CERTIFICATES.items():
        conn.execute("INSERT OR IGNORE INTO items(id,name,category,rarity,description,value,sellable,source,created_at) VALUES(?,?,'certificate',?,?,0,0,?,?)",
                     (cid, name, rarity, f"Обменивается на {value} кредитов.", "Шахта, кейсы, события", now()))
