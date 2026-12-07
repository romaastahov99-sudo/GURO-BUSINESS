from guro_errors import GameError
import guro_game_counters as counters
import guro_game_progression as progression
from guro_game_data import ORE_PRICE, XP_SELL
from guro_game_economy import add_money


def add_item(conn, uid: int, item: str, qty: int) -> None:
    if qty <= 0:
        raise ValueError("qty must be positive")
    conn.execute(
        "INSERT INTO inventory(user_id,item,amount) VALUES(?,?,?) "
        "ON CONFLICT(user_id,item) DO UPDATE SET amount=amount+excluded.amount",
        (uid, item, qty),
    )


def list_items(conn, uid: int):
    return conn.execute(
        "SELECT item,amount FROM inventory WHERE user_id=? AND amount>0 ORDER BY amount DESC",
        (uid,),
    ).fetchall()


def sell_ores(conn, uid: int, events=None):
    """Продаёт всю руду. Возвращает (итого, [(ресурс, кол-во, сумма), ...])."""
    sold, total = [], 0
    for row in list_items(conn, uid):
        item, amount = row["item"], row["amount"]
        price = ORE_PRICE.get(item)
        if price is None:
            continue
        cur = conn.execute(
            "UPDATE inventory SET amount=0 WHERE user_id=? AND item=? AND amount=?",
            (uid, item, amount),
        )
        if cur.rowcount == 1:
            sold.append((item, amount, amount * price))
            total += amount * price
    if total <= 0:
        raise GameError("Нечего продавать — в инвентаре нет руды.")
    add_money(conn, uid, total, "sell_ores")
    counters.bump(conn, uid, "ore_sold_value", total)
    progression.add_xp(conn, uid, XP_SELL, events)
    return total, sold
