"""Единственное место, где меняются деньги. Каждое изменение пишется в ledger."""
import time

from guro_errors import GameError
from guro_fmt import money

_FIELDS = ("balance", "bank")


def now() -> int:
    return int(time.time())


def get_user(conn, uid):
    return conn.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()


def require_user(conn, uid):
    user = get_user(conn, uid)
    if user is None:
        raise GameError("Профиль не найден. Отправь /start.")
    return user


def adjust(conn, uid: int, field: str, delta: int, reason: str) -> int:
    """Атомарно меняет balance/bank. Уход в минус невозможен. Возвращает новое значение."""
    if field not in _FIELDS:
        raise ValueError(f"unsupported field {field}")
    delta = int(delta)
    if delta == 0:
        row = require_user(conn, uid)
        return row[field]
    cur = conn.execute(
        f"UPDATE users SET {field}={field}+? WHERE user_id=? AND {field}+?>=0",
        (delta, uid, delta),
    )
    if cur.rowcount != 1:
        require_user(conn, uid)
        raise GameError("Недостаточно средств.")
    after = conn.execute(f"SELECT {field} FROM users WHERE user_id=?", (uid,)).fetchone()[0]
    conn.execute(
        "INSERT INTO ledger(user_id,field,delta,balance_after,reason,created_at) VALUES(?,?,?,?,?,?)",
        (uid, field, delta, after, reason, now()),
    )
    return after


def add_money(conn, uid, amount, reason):
    if amount <= 0:
        raise ValueError("amount must be positive")
    return adjust(conn, uid, "balance", amount, reason)


def spend_money(conn, uid, amount, reason):
    if amount < 0:
        raise ValueError("amount must be non-negative")
    if amount == 0:
        return require_user(conn, uid)["balance"]
    user = require_user(conn, uid)
    if user["balance"] < amount:
        raise GameError(f"Не хватает {money(amount - user['balance'])}")
    return adjust(conn, uid, "balance", -amount, reason)
