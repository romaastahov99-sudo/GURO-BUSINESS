"""Переводы денег и предметов между игроками. Один перевод = одна транзакция + запись в transfers."""
from guro_errors import GameError
from guro_fmt import money
import guro_game_antifraud as antifraud
import guro_game_catalog as catalog
import guro_game_inventory as inventory
import guro_game_penalties as penalties
import guro_game_reputation as reputation
from guro_game_data import FLAG_PAIR_COUNT, FLAG_TRANSFER, TRANSFER_DAILY_MAX, TRANSFER_DAILY_PER_LEVEL, TRANSFER_FEE_PCT, TRANSFER_MIN_LEVEL
from guro_game_economy import adjust, get_user, now, require_user


def daily_limit(level: int) -> int:
    return min(TRANSFER_DAILY_MAX, TRANSFER_DAILY_PER_LEVEL * level)


def _check_parties(conn, from_id, to_id, t):
    if from_id == to_id:
        raise GameError("Нельзя переводить самому себе.")
    sender = require_user(conn, from_id)
    receiver = get_user(conn, to_id)
    if receiver is None:
        raise GameError("Получатель не зарегистрирован в игре.")
    if sender["level"] < TRANSFER_MIN_LEVEL:
        raise GameError(f"Переводы доступны с уровня {TRANSFER_MIN_LEVEL}.")
    if penalties.active_block(conn, to_id, t) is not None:
        raise GameError("Получатель заблокирован, перевод невозможен.")
    return sender, receiver


def _duplicate(conn, key):
    return key is not None and conn.execute("SELECT 1 FROM transfers WHERE idem_key=?", (key,)).fetchone() is not None


def sent_last_day(conn, uid: int, t: int) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM transfers WHERE from_id=? AND kind='money' AND created_at>=?", (uid, t - 86400)
    ).fetchone()[0]


def send_money(conn, from_id: int, to_id: int, amount: int, key=None, t=None):
    """Возвращает {'id','amount','fee'} или None, если это повтор уже выполненного запроса (idem key)."""
    t = now() if t is None else int(t)
    if amount <= 0:
        raise GameError("Сумма должна быть положительной.")
    if _duplicate(conn, key):
        return None
    sender, _ = _check_parties(conn, from_id, to_id, t)
    reputation.require(conn, from_id, "transfer", amount)
    fee = amount * TRANSFER_FEE_PCT // 100
    limit = daily_limit(sender["level"])
    used = sent_last_day(conn, from_id, t)
    if used + amount > limit:
        raise GameError(f"Суточный лимит переводов: {money(limit)}. Осталось сегодня: {money(max(0, limit - used))}.")
    if sender["balance"] < amount + fee:
        raise GameError(f"Недостаточно средств: нужно {money(amount + fee)} (с комиссией {TRANSFER_FEE_PCT}%).")
    tid = conn.execute(
        "INSERT INTO transfers(idem_key,from_id,to_id,kind,amount,fee,created_at) VALUES(?,?,?,'money',?,?,?)",
        (key, from_id, to_id, amount, fee, t),
    ).lastrowid
    adjust(conn, from_id, "balance", -(amount + fee), f"transfer_out:{tid}")
    adjust(conn, to_id, "balance", amount, f"transfer_in:{tid}")
    if amount >= FLAG_TRANSFER:
        antifraud.raise_flag(conn, from_id, "large_transfer", "medium", f"перевод {amount} G игроку {to_id}", str(tid), t)
    pair = conn.execute(
        "SELECT COUNT(*) FROM transfers WHERE from_id=? AND to_id=? AND created_at>=?", (from_id, to_id, t - 86400)
    ).fetchone()[0]
    if pair >= FLAG_PAIR_COUNT:
        antifraud.raise_flag(conn, from_id, "repeat_transfers", "medium", f"{pair} переводов игроку {to_id} за сутки", str(tid), t)
    return {"id": tid, "amount": amount, "fee": fee}


def send_item(conn, from_id: int, to_id: int, token: str, qty: int, key=None, t=None):
    t = now() if t is None else int(t)
    if qty <= 0:
        raise GameError("Количество должно быть положительным.")
    if _duplicate(conn, key):
        return None
    _check_parties(conn, from_id, to_id, t)
    reputation.require(conn, from_id, "transfer", 0)
    item = catalog.resolve(conn, token)
    if item is None:
        raise GameError("Предмет не найден. Названия смотри в /inventory.")
    if not item["tradable"]:
        raise GameError(f"«{item['name']}» нельзя передавать.")
    tid = conn.execute(
        "INSERT INTO transfers(idem_key,from_id,to_id,kind,item_id,amount,fee,created_at) VALUES(?,?,?,'item',?,?,0,?)",
        (key, from_id, to_id, item["id"], qty, t),
    ).lastrowid
    inventory.take_item(conn, from_id, item["id"], qty, f"transfer_out:{tid}")
    inventory.add_item(conn, to_id, item["id"], qty, f"transfer_in:{tid}")
    return {"id": tid, "item": item, "amount": qty}


def history(conn, uid: int, limit: int = 10):
    return conn.execute(
        "SELECT t.*, c.name AS item_name, f.first_name AS from_name, r.first_name AS to_name FROM transfers t "
        "LEFT JOIN items c ON c.id=t.item_id LEFT JOIN users f ON f.user_id=t.from_id LEFT JOIN users r ON r.user_id=t.to_id "
        "WHERE t.from_id=? OR t.to_id=? ORDER BY t.id DESC LIMIT ?", (uid, uid, limit)
    ).fetchall()
