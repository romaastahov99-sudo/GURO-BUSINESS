"""Кредиты: один активный на игрока, лимит от уровня, фиксированная ставка, штраф за просрочку."""
from guro_errors import GameError
from guro_fmt import money
import guro_game_counters as counters
from guro_game_data import LOAN_DAYS, LOAN_LATE_FEE_PCT, LOAN_MAX, LOAN_MIN_LEVEL, LOAN_PER_LEVEL, LOAN_RATE_PCT, LOAN_STEPS
from guro_game_economy import add_money, adjust, now, require_user, spend_money


def limit_for(level: int) -> int:
    if level < LOAN_MIN_LEVEL:
        return 0
    return min(LOAN_MAX, LOAN_PER_LEVEL * level)


def active_loan(conn, uid: int):
    return conn.execute(
        "SELECT * FROM loans WHERE user_id=? AND status IN ('active','overdue')", (uid,)
    ).fetchone()


def amount_due(loan) -> int:
    return loan["principal"] + loan["interest"] + loan["late_fee"] - loan["repaid"]


def history(conn, uid: int, limit: int = 5):
    return conn.execute("SELECT * FROM loans WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


def take(conn, uid: int, amount: int, t=None) -> int:
    t = now() if t is None else int(t)
    user = require_user(conn, uid)
    if user["level"] < LOAN_MIN_LEVEL:
        raise GameError(f"Кредиты доступны с уровня {LOAN_MIN_LEVEL}.")
    if amount not in LOAN_STEPS:
        raise GameError("Недопустимая сумма кредита.")
    if amount > limit_for(user["level"]):
        raise GameError(f"Твой лимит кредита — {money(limit_for(user['level']))}.")
    if active_loan(conn, uid) is not None:
        raise GameError("У тебя уже есть непогашенный кредит.")
    interest = max(1, amount * LOAN_RATE_PCT // 100)
    cur = conn.execute(
        "INSERT INTO loans(user_id,principal,interest,taken_at,due_at) VALUES(?,?,?,?,?)",
        (uid, amount, interest, t, t + LOAN_DAYS * 86400),
    )
    add_money(conn, uid, amount, f"loan_take:{cur.lastrowid}")
    counters.bump(conn, uid, "loans_taken")
    return cur.lastrowid


def repay(conn, uid: int) -> int:
    """Полное погашение наличными. Возвращает уплаченную сумму."""
    loan = active_loan(conn, uid)
    if loan is None:
        raise GameError("У тебя нет кредита.")
    due = amount_due(loan)
    spend_money(conn, uid, due, f"loan_repay:{loan['id']}")
    cur = conn.execute(
        "UPDATE loans SET status='repaid', repaid=repaid+?, closed_at=? WHERE id=? AND status IN ('active','overdue')",
        (due, now(), loan["id"]),
    )
    if cur.rowcount != 1:
        raise GameError("Кредит уже закрыт.")
    counters.bump(conn, uid, "loans_repaid")
    counters.bump(conn, uid, "bank_fees_paid", loan["interest"] + loan["late_fee"])
    return due


def settle(conn, uid: int, t=None):
    """Просрочка: разовый штраф и автосписание с наличных, затем со счёта. Возвращает уведомления."""
    t = now() if t is None else int(t)
    notes = []
    loan = active_loan(conn, uid)
    if loan is None or loan["due_at"] > t:
        return notes
    if loan["status"] == "active":
        fee = max(1, loan["principal"] * LOAN_LATE_FEE_PCT // 100)
        conn.execute(
            "UPDATE loans SET status='overdue', late_fee=? WHERE id=? AND status='active'", (fee, loan["id"])
        )
        notes.append(f"⚠️ Кредит просрочен. Начислен штраф {money(fee)}.")
        loan = active_loan(conn, uid)
    due = amount_due(loan)
    user = require_user(conn, uid)
    paid = 0
    for field in ("balance", "bank"):
        take_now = min(due - paid, user[field])
        if take_now > 0:
            adjust(conn, uid, field, -take_now, f"loan_autopay:{loan['id']}")
            paid += take_now
    if paid:
        remaining = due - paid
        conn.execute(
            "UPDATE loans SET repaid=repaid+?, status=?, closed_at=? WHERE id=?",
            (paid, "repaid" if remaining == 0 else "overdue", t if remaining == 0 else None, loan["id"]),
        )
        if remaining == 0:
            counters.bump(conn, uid, "loans_repaid")
            counters.bump(conn, uid, "bank_fees_paid", loan["interest"] + loan["late_fee"])
            notes.append(f"💳 Кредит погашен автоматически: списано {money(paid)}.")
        else:
            notes.append(f"💳 Автосписание по кредиту: {money(paid)}. Остаток долга: {money(remaining)}.")
    return notes
