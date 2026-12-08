"""Срочные вклады. Проценты начисляются лениво: при открытии банка закрываются созревшие вклады."""
from guro_errors import GameError
from guro_fmt import money
import guro_game_counters as counters
from guro_game_data import DEPOSIT_KINDS, EARLY_CLOSE_FEE_PCT, MAX_DEPOSIT, MAX_OPEN_DEPOSITS
from guro_game_economy import adjust, now, require_user


def open_deposits(conn, uid: int):
    return conn.execute(
        "SELECT * FROM deposits WHERE user_id=? AND status='open' ORDER BY matures_at", (uid,)
    ).fetchall()


def open_deposit(conn, uid: int, kind: str, amount: int, t=None) -> int:
    t = now() if t is None else int(t)
    spec = DEPOSIT_KINDS.get(kind)
    if spec is None:
        raise GameError("Неизвестный вид вклада.")
    if amount < spec["min"]:
        raise GameError(f"Минимальная сумма для этого вклада — {money(spec['min'])}.")
    if amount > MAX_DEPOSIT:
        raise GameError(f"Максимальная сумма одного вклада — {money(MAX_DEPOSIT)}.")
    user = require_user(conn, uid)
    if len(open_deposits(conn, uid)) >= MAX_OPEN_DEPOSITS:
        raise GameError(f"Одновременно можно держать не больше {MAX_OPEN_DEPOSITS} вкладов.")
    if user["bank"] < amount:
        raise GameError("На банковском счёте недостаточно средств. Сначала внеси деньги на счёт.")
    interest = amount * spec["rate_pct"] // 100
    cur = conn.execute(
        "INSERT INTO deposits(user_id,kind,principal,interest,opened_at,matures_at) VALUES(?,?,?,?,?,?)",
        (uid, kind, amount, interest, t, t + spec["hours"] * 3600),
    )
    adjust(conn, uid, "bank", -amount, f"term_open:{cur.lastrowid}")
    counters.bump(conn, uid, "deposits_opened")
    return cur.lastrowid


def settle(conn, uid: int, t=None):
    """Закрывает созревшие вклады, зачисляя тело и проценты на счёт. Возвращает тексты уведомлений."""
    t = now() if t is None else int(t)
    notes = []
    rows = conn.execute(
        "SELECT * FROM deposits WHERE user_id=? AND status='open' AND matures_at<=?", (uid, t)
    ).fetchall()
    for r in rows:
        payout = r["principal"] + r["interest"]
        cur = conn.execute(
            "UPDATE deposits SET status='closed', closed_at=?, payout=? WHERE id=? AND status='open'",
            (t, payout, r["id"]),
        )
        if cur.rowcount != 1:
            continue
        adjust(conn, uid, "bank", payout, f"term_payout:{r['id']}")
        counters.bump(conn, uid, "interest_earned", r["interest"])
        name = DEPOSIT_KINDS.get(r["kind"], {}).get("name", r["kind"])
        notes.append(f"💼 Вклад «{name}» завершён: +{money(payout)} на счёт (проценты {money(r['interest'])}).")
    return notes


def close_early(conn, uid: int, dep_id: int, t=None) -> int:
    """Досрочное закрытие: проценты не выплачиваются, с тела удерживается комиссия."""
    t = now() if t is None else int(t)
    row = conn.execute("SELECT * FROM deposits WHERE id=? AND user_id=?", (dep_id, uid)).fetchone()
    if row is None or row["status"] != "open":
        raise GameError("Вклад не найден или уже закрыт.")
    if row["matures_at"] <= t:
        raise GameError("Срок вклада вышел — он закроется с процентами при открытии банка.")
    fee = row["principal"] * EARLY_CLOSE_FEE_PCT // 100
    payout = row["principal"] - fee
    cur = conn.execute(
        "UPDATE deposits SET status='closed', closed_at=?, payout=? WHERE id=? AND status='open'",
        (t, payout, dep_id),
    )
    if cur.rowcount != 1:
        raise GameError("Вклад уже закрыт.")
    adjust(conn, uid, "bank", payout, f"term_early:{dep_id}")
    counters.bump(conn, uid, "bank_fees_paid", fee)
    return payout
