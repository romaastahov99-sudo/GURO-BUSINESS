"""Единственное место, где меняются деньги. Каждое изменение пишется в ledger."""
import time
import uuid

from guro_errors import GameError
from guro_fmt import money
import guro_game_antifraud as antifraud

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


def new_op_id() -> str:
    return uuid.uuid4().hex[:12]


def adjust(conn, uid: int, field: str, delta: int, reason: str, actor=None, op_id=None) -> int:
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
    t = now()
    op = op_id or new_op_id()
    conn.execute(
        "INSERT INTO ledger(user_id,field,delta,balance_after,reason,created_at,op_id,actor) VALUES(?,?,?,?,?,?,?,?)",
        (uid, field, delta, after, reason, t, op, actor),
    )
    if delta > 0:
        antifraud.check_gain(conn, uid, field, delta, reason, op, t)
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
