"""Оптовый рынок товаров между игроками. Предмет с момента выставления лежит в эскроу (снят с инвентаря продавца);
покупка — одна транзакция: деньги, комиссия, предметы, запись сделки. Частичная покупка допускается."""
from guro_errors import GameError
import guro_game_catalog as catalog
import guro_game_counters as counters
import guro_game_inventory as inventory
import guro_game_reputation as reputation
from guro_game_data import ENERGY_TYPE_IDS, MARKET_FEE_PCT, MARKET_MAX_OFFERS, MARKET_PAGE
from guro_game_economy import add_money, now, require_user, spend_money

SORTS = {"price": "o.price_unit ASC, o.id", "price_desc": "o.price_unit DESC, o.id", "new": "o.id DESC", "qty": "o.qty_left DESC, o.id"}
_SEL = ("SELECT o.*, c.name AS item_name, u.first_name AS seller_name FROM market_offers o JOIN items c ON c.id=o.item_id "
        "LEFT JOIN users u ON u.user_id=o.seller_id")


def get(conn, offer_id: int):
    return conn.execute(f"{_SEL} WHERE o.id=?", (offer_id,)).fetchone()


def create_offer(conn, seller: int, token: str, qty: int, price_unit: int, t=None) -> int:
    t = now() if t is None else int(t)
    require_user(conn, seller)
    reputation.require(conn, seller, "list")
    item = catalog.resolve(conn, token)
    if item is None:
        raise GameError("Предмет не найден. Названия смотри в /inventory.")
    if not item["tradable"]:
        raise GameError(f"«{item['name']}» нельзя продавать.")
    if qty <= 0 or price_unit <= 0:
        raise GameError("Количество и цена за штуку должны быть положительными.")
    if conn.execute("SELECT COUNT(*) FROM market_offers WHERE seller_id=? AND status='active'", (seller,)).fetchone()[0] >= MARKET_MAX_OFFERS:
        raise GameError(f"Одновременно можно держать не больше {MARKET_MAX_OFFERS} предложений.")
    oid = conn.execute("INSERT INTO market_offers(seller_id,item_id,qty_total,qty_left,price_unit,created_at) VALUES(?,?,?,?,?,?)",
                       (seller, item["id"], qty, qty, price_unit, t)).lastrowid
    inventory.take_item(conn, seller, item["id"], qty, f"market_escrow:{oid}")
    counters.bump(conn, seller, "market_offers")
    return oid


def buy(conn, buyer: int, offer_id: int, qty: int, t=None):
    t = now() if t is None else int(t)
    require_user(conn, buyer)
    reputation.require(conn, buyer, "bid")
    o = get(conn, offer_id)
    if o is None or o["status"] != "active":
        raise GameError("Предложение закрыто или не найдено.")
    if o["seller_id"] == buyer:
        raise GameError("Нельзя купить у самого себя.")
    if qty <= 0 or qty > o["qty_left"]:
        raise GameError(f"Доступно: {o['qty_left']} шт.")
    cost = qty * o["price_unit"]
    fee = cost * MARKET_FEE_PCT // 100
    cur = conn.execute(
        "UPDATE market_offers SET qty_left=qty_left-?, status=CASE WHEN qty_left-?=0 THEN 'sold' ELSE 'active' END, "
        "closed_at=CASE WHEN qty_left-?=0 THEN ? ELSE NULL END WHERE id=? AND status='active' AND qty_left>=?",
        (qty, qty, qty, t, offer_id, qty))
    if cur.rowcount != 1:
        raise GameError("Кто-то успел купить раньше. Обнови список.")
    spend_money(conn, buyer, cost, f"market_buy:{offer_id}")
    if cost - fee > 0:
        add_money(conn, o["seller_id"], cost - fee, f"market_sale:{offer_id}")
    inventory.add_item(conn, buyer, o["item_id"], qty, f"market_buy:{offer_id}")
    conn.execute("INSERT INTO market_trades(offer_id,item_id,seller_id,buyer_id,qty,price_unit,fee,created_at) VALUES(?,?,?,?,?,?,?,?)",
                 (offer_id, o["item_id"], o["seller_id"], buyer, qty, o["price_unit"], fee, t))
    counters.bump(conn, buyer, "market_bought", qty)
    counters.bump(conn, o["seller_id"], "market_sold_value", cost)
    reputation.record_deal(conn, "market", offer_id, o["seller_id"], buyer, cost, t)
    return get(conn, offer_id), cost, fee


def cancel(conn, seller: int, offer_id: int, forced=False, t=None):
    t = now() if t is None else int(t)
    o = get(conn, offer_id)
    if o is None or (not forced and o["seller_id"] != seller):
        raise GameError("Предложение не найдено.")
    if conn.execute("UPDATE market_offers SET status='cancelled', closed_at=? WHERE id=? AND status='active'", (t, offer_id)).rowcount != 1:
        raise GameError("Предложение уже закрыто.")
    if o["qty_left"] > 0:
        inventory.add_item(conn, o["seller_id"], o["item_id"], o["qty_left"], f"market_return:{offer_id}")
    return o


def offers_page(conn, item="all", sort="price", page=0, size=MARKET_PAGE):
    where, args = ["o.status='active'"], []
    if item != "all":
        where.append("o.item_id=?")
        args.append(item)
    cond = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM market_offers o WHERE {cond}", args).fetchone()[0]
    rows = conn.execute(f"{_SEL} WHERE {cond} ORDER BY {SORTS.get(sort, SORTS['price'])} LIMIT ? OFFSET ?", [*args, size, page * size]).fetchall()
    return rows, total


def my_offers(conn, uid: int):
    return conn.execute(f"{_SEL} WHERE o.seller_id=? AND o.status='active' ORDER BY o.id DESC", (uid,)).fetchall()


def price_stats(conn, item: str, t=None) -> dict:
    t = now() if t is None else int(t)
    ask = conn.execute("SELECT MIN(price_unit) FROM market_offers WHERE item_id=? AND status='active'", (item,)).fetchone()[0]
    last = conn.execute("SELECT price_unit FROM market_trades WHERE item_id=? ORDER BY id DESC LIMIT 1", (item,)).fetchone()
    vol = conn.execute("SELECT COALESCE(SUM(qty),0), COALESCE(SUM(qty*price_unit),0) FROM market_trades WHERE item_id=? AND created_at>=?", (item, t - 86400)).fetchone()
    return {"ask": ask, "last": last[0] if last else None, "volume": vol[0], "avg": (vol[1] // vol[0]) if vol[0] else None}


def trades(conn, item: str, limit: int = 8):
    return conn.execute("SELECT t.*, c.name AS item_name FROM market_trades t JOIN items c ON c.id=t.item_id WHERE t.item_id=? ORDER BY t.id DESC LIMIT ?", (item, limit)).fetchall()


def shares(conn, item: str, days: int = 7, t=None, limit: int = 5):
    """Доля рынка = доля игрока в реальном производстве предмета за период. Сделки между игроками долю не меняют,
    поэтому «накрутить» её фиктивными продажами между своими аккаунтами нельзя."""
    t = now() if t is None else int(t)
    total = conn.execute("SELECT COALESCE(SUM(qty),0) FROM production_log WHERE item_id=? AND created_at>=?", (item, t - days * 86400)).fetchone()[0]
    rows = conn.execute("SELECT p.user_id, u.first_name, SUM(p.qty) AS q FROM production_log p LEFT JOIN users u ON u.user_id=p.user_id "
                        "WHERE p.item_id=? AND p.created_at>=? GROUP BY p.user_id ORDER BY q DESC, p.user_id LIMIT ?", (item, t - days * 86400, limit)).fetchall()
    return total, [(r["user_id"], r["first_name"], r["q"], r["q"] * 1000 // total / 10 if total else 0) for r in rows]


def energy_overview(conn, uid: int) -> dict:
    ph = ",".join("?" * len(ENERGY_TYPE_IDS))
    mine = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(t.price),0) FROM assets a JOIN asset_types t ON t.id=a.type_id WHERE a.owner_id=? AND t.id IN ({ph})", (uid, *ENERGY_TYPE_IDS)).fetchone()
    return {"count": mine[0], "value": mine[1]}
