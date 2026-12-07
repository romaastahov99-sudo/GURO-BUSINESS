from datetime import datetime

from guro_errors import GameError
import guro_game_inventory as inventory
from guro_game_data import ADMIN_MAX_AMOUNT, ORE_PRICE
from guro_game_economy import adjust, require_user


def _audit(conn, admin_id, target_id, action, amount):
    conn.execute(
        "INSERT INTO audit(admin_id,target_id,action,amount,created_at) VALUES(?,?,?,?,?)",
        (admin_id, target_id, action, amount, datetime.now().isoformat()),
    )


def grant(conn, admin_id: int, target: int, amount: int) -> int:
    """Выдача/изъятие денег. Баланс не уходит ниже нуля. Возвращает реальную дельту."""
    if abs(amount) > ADMIN_MAX_AMOUNT or amount == 0:
        raise GameError("Сумма должна быть ненулевой и не больше 1 000 000 000 000.")
    user = require_user(conn, target)
    delta = max(amount, -user["balance"])
    if delta:
        adjust(conn, target, "balance", delta, f"admin_grant:{admin_id}")
    _audit(conn, admin_id, target, "grant", delta)
    return delta


def set_vip(conn, admin_id: int, target: int) -> None:
    require_user(conn, target)
    conn.execute("UPDATE users SET vip=1 WHERE user_id=?", (target,))
    _audit(conn, admin_id, target, "vip", 0)


def give_ore(conn, admin_id: int, target: int, item: str, qty: int) -> int:
    if item not in ORE_PRICE:
        raise GameError("Неизвестный ресурс.")
    if qty == 0 or abs(qty) > ADMIN_MAX_AMOUNT:
        raise GameError("Некорректное количество.")
    require_user(conn, target)
    if qty > 0:
        inventory.add_item(conn, target, item, qty)
        delta = qty
    else:
        row = conn.execute(
            "SELECT amount FROM inventory WHERE user_id=? AND item=?", (target, item)
        ).fetchone()
        have = row["amount"] if row else 0
        delta = -min(have, -qty)
        if delta:
            conn.execute(
                "UPDATE inventory SET amount=amount+? WHERE user_id=? AND item=?", (delta, target, item)
            )
    _audit(conn, admin_id, target, f"ore:{item}", delta)
    return delta
