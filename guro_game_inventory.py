from guro_errors import GameError
import guro_game_catalog as catalog
import guro_game_counters as counters
import guro_game_progression as progression
from guro_game_data import XP_SELL, city_price_pct
from guro_game_economy import add_money, new_op_id, now, require_user


def _journal(conn, uid, item_id, delta, after, reason, actor, op_id):
    conn.execute(
        "INSERT INTO item_journal(user_id,item_id,delta,amount_after,reason,actor,op_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (uid, item_id, delta, after, reason, actor, op_id or new_op_id(), now()),
    )


def amount_of(conn, uid: int, item_id: str) -> int:
    row = conn.execute("SELECT amount FROM inventory WHERE user_id=? AND item=?", (uid, item_id)).fetchone()
    return row["amount"] if row else 0


def add_item(conn, uid: int, item_id: str, qty: int, reason: str = "game", actor=None, op_id=None) -> int:
    """Единственный путь выдачи предмета. Предмет должен быть в каталоге. Пишет журнал."""
    if qty <= 0:
        raise ValueError("qty must be positive")
    catalog.require(conn, item_id)
    require_user(conn, uid)
    conn.execute(
        "INSERT INTO inventory(user_id,item,amount) VALUES(?,?,?) "
        "ON CONFLICT(user_id,item) DO UPDATE SET amount=amount+excluded.amount",
        (uid, item_id, qty),
    )
    after = amount_of(conn, uid, item_id)
    _journal(conn, uid, item_id, qty, after, reason, actor, op_id)
    return after


def take_item(conn, uid: int, item_id: str, qty: int, reason: str = "game", actor=None, op_id=None) -> int:
    """Единственный путь изъятия предмета. Нельзя уйти в минус."""
    if qty <= 0:
        raise ValueError("qty must be positive")
    cur = conn.execute(
        "UPDATE inventory SET amount=amount-? WHERE user_id=? AND item=? AND amount>=?", (qty, uid, item_id, qty)
    )
    if cur.rowcount != 1:
        raise GameError("Недостаточно предметов.")
    after = amount_of(conn, uid, item_id)
    _journal(conn, uid, item_id, -qty, after, reason, actor, op_id)
    return after


def list_items(conn, uid: int):
    return conn.execute(
        "SELECT i.item AS item, i.amount AS amount, COALESCE(c.name, i.item) AS name, COALESCE(c.rarity,'common') AS rarity "
        "FROM inventory i LEFT JOIN items c ON c.id=i.item WHERE i.user_id=? AND i.amount>0 ORDER BY i.amount DESC",
        (uid,),
    ).fetchall()


def sell_ores(conn, uid: int, events=None):
    """Продаёт всю руду по цене из каталога. Возвращает (итого, [(название, кол-во, сумма), ...])."""
    return _sell(conn, uid, "ore", "sell_ores", "Нечего продавать — в инвентаре нет руды.", events)


def sell_goods(conn, uid: int, events=None):
    """Продаёт всю готовую продукцию (категория product) по цене из каталога."""
    return _sell(conn, uid, "product", "sell_goods", "Нечего продавать — нет готовой продукции.", events)


def _sell(conn, uid, category, reason, empty_msg, events):
    sold, total = [], 0
    op = new_op_id()
    pct = city_price_pct(conn.execute("SELECT city FROM users WHERE user_id=?", (uid,)).fetchone()["city"], category)
    rows = conn.execute(
        "SELECT i.item, i.amount, c.name, c.value FROM inventory i JOIN items c ON c.id=i.item "
        "WHERE i.user_id=? AND i.amount>0 AND c.category=? AND c.sellable=1 AND c.value>0",
        (uid, category),
    ).fetchall()
    for r in rows:
        take_item(conn, uid, r["item"], r["amount"], reason, None, op)
        gain = r["amount"] * r["value"] * pct // 100
        sold.append((r["name"], r["amount"], gain))
        total += gain
    if total <= 0:
        raise GameError(empty_msg)
    add_money(conn, uid, total, reason)
    counters.bump(conn, uid, "ore_sold_value", total)
    progression.add_xp(conn, uid, XP_SELL, events)
    return total, sold
