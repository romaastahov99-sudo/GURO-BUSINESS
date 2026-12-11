from guro_errors import GameError
import guro_game_counters as counters
import guro_game_deposits as deposits
import guro_game_loans as loans
from guro_game_economy import adjust, now, require_user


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


def deposit_all(conn, uid: int) -> int:
    amount = require_user(conn, uid)["balance"]
    if amount <= 0:
        raise GameError("На руках нет денег.")
    deposit(conn, uid, amount)
    return amount


def withdraw_all(conn, uid: int) -> int:
    amount = require_user(conn, uid)["bank"]
    if amount <= 0:
        raise GameError("На счёте нет денег.")
    withdraw(conn, uid, amount)
    return amount


def settle_all(conn, uid: int, t=None):
    """Ленивые начисления: созревшие вклады и просроченный кредит. Возвращает уведомления."""
    t = now() if t is None else int(t)
    require_user(conn, uid)
    return deposits.settle(conn, uid, t) + loans.settle(conn, uid, t)


def overview(conn, uid: int):
    user = require_user(conn, uid)
    open_deps = deposits.open_deposits(conn, uid)
    return {
        "user": user,
        "deposits": open_deps,
        "locked": sum(d["principal"] for d in open_deps),
        "loan": loans.active_loan(conn, uid),
        "loan_limit": loans.limit_for(user["level"]),
        "loan_history": loans.history(conn, uid),
        "stats": counters.all_stats(conn, uid),
    }


def statement(conn, uid: int, limit: int = 10):
    """Выписка: движения по счёту и по кредитам."""
    return conn.execute(
        "SELECT field,delta,balance_after,reason,created_at FROM ledger "
        "WHERE user_id=? AND (field='bank' OR reason LIKE 'loan_%') ORDER BY id DESC LIMIT ?",
        (uid, limit),
    ).fetchall()
