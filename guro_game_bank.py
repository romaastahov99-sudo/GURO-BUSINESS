from guro_errors import GameError
from guro_game_economy import adjust, require_user


def deposit(conn, uid: int, amount: int) -> None:
    if amount <= 0:
        raise GameError("Некорректная сумма.")
    user = require_user(conn, uid)
    if user["balance"] < amount:
        raise GameError("Недостаточно денег на руках.")
    adjust(conn, uid, "balance", -amount, "bank_deposit")
    adjust(conn, uid, "bank", amount, "bank_deposit")


def withdraw(conn, uid: int, amount: int) -> None:
    if amount <= 0:
        raise GameError("Некорректная сумма.")
    user = require_user(conn, uid)
    if user["bank"] < amount:
        raise GameError("Недостаточно средств в банке.")
    adjust(conn, uid, "bank", -amount, "bank_withdraw")
    adjust(conn, uid, "balance", amount, "bank_withdraw")
