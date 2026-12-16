"""Аукцион. Предмет на время торгов находится в эскроу (снят с инвентаря продавца), деньги лидера торгов — зарезервированы
(сняты с баланса). Каждое движение денег/предметов идёт через ledger/item_journal. Завершение — ровно один раз."""
from guro_errors import GameError
from guro_fmt import money
import guro_game_antifraud as antifraud
import guro_game_assets as assets
import guro_game_cars as cars
import guro_game_catalog as catalog
import guro_game_counters as counters
import guro_game_hall as hall
import guro_game_inventory as inventory
import guro_game_news as news
import guro_game_reputation as reputation
from guro_game_data import AUCTION_BID_CANCEL_LOCK, AUCTION_FEE_PCT, AUCTION_HOURS, AUCTION_MAX_ACTIVE, AUCTION_PAIR_FLAG, AUCTION_SNIPE_EXTEND, AUCTION_SNIPE_WINDOW, NEWS_RECORD_MIN, PAGE_SIZE
from guro_game_economy import adjust, now, require_user

SORTS = {"end": "a.ends_at ASC", "new": "a.id DESC", "price": "COALESCE(a.current_bid, a.start_price) DESC",
         "cheap": "COALESCE(a.current_bid, a.start_price) ASC"}
_FROM = ("FROM auctions a LEFT JOIN items c ON c.id=a.item_id LEFT JOIN cars car ON car.id=a.car_id "
         "LEFT JOIN car_models m ON m.id=car.model_id LEFT JOIN assets ast ON ast.id=a.asset_id LEFT JOIN asset_types at ON at.id=ast.type_id")
_CAT = "COALESCE(c.category, CASE WHEN a.kind='car' THEN 'car' ELSE 'asset' END)"
_NAME = "COALESCE(c.name, m.name, at.name)"
_SELECT = ("SELECT a.*, " + _NAME + " AS item_name, " + _CAT + " AS category, COALESCE(c.rarity, m.rarity, at.rarity) AS rarity, "
           "car.serial AS car_serial, m.limit_total AS car_limit, m.id AS model_id, ast.serial AS asset_serial, at.limit_total AS asset_limit, "
           "at.id AS asset_type_id, ast.level AS asset_level, s.first_name AS seller_name, b.first_name AS bidder_name "
           + _FROM + " LEFT JOIN users s ON s.user_id=a.seller_id LEFT JOIN users b ON b.user_id=a.current_bidder")


def get(conn, aid: int):
    return conn.execute(f"{_SELECT} WHERE a.id=?", (aid,)).fetchone()


def min_next(a) -> int:
    return a["start_price"] if a["current_bid"] is None else a["current_bid"] + a["min_step"]


def reserve_state(a) -> str:
    if a["reserve_price"] is None:
        return "none"
    return "met" if (a["current_bid"] or 0) >= a["reserve_price"] else "not_met"


def _active(conn, aid: int, t: int):
    a = get(conn, aid)
    if a is None:
        raise GameError("Лот не найден.")
    if a["status"] != "active" or a["ends_at"] <= t:
        raise GameError("Торги по этому лоту уже завершены.")
    return a


def create(conn, seller: int, token: str, qty: int, start: int, hours: int, buyout=None, reserve=None, note="", t=None) -> int:
    t = now() if t is None else int(t)
    require_user(conn, seller)
    reputation.require(conn, seller, "list")
    if hours not in AUCTION_HOURS:
        raise GameError("Длительность торгов: " + ", ".join(f"{h} ч" for h in AUCTION_HOURS))
    if qty <= 0 or start <= 0:
        raise GameError("Количество и стартовая цена должны быть положительными.")
    item = catalog.resolve(conn, token)
    if item is None:
        raise GameError("Предмет не найден. Названия смотри в /inventory.")
    if not item["tradable"]:
        raise GameError(f"«{item['name']}» нельзя продавать на аукционе.")
    if buyout is not None and buyout <= start:
        raise GameError("Цена выкупа должна быть выше стартовой.")
    if reserve is not None and reserve < start:
        raise GameError("Резервная цена не может быть ниже стартовой.")
    if reserve is not None and buyout is not None and reserve > buyout:
        raise GameError("Резервная цена не может быть выше цены выкупа.")
    active = conn.execute("SELECT COUNT(*) FROM auctions WHERE seller_id=? AND status='active'", (seller,)).fetchone()[0]
    if active >= AUCTION_MAX_ACTIVE:
        raise GameError(f"Одновременно можно держать не больше {AUCTION_MAX_ACTIVE} лотов.")
    aid = conn.execute(
        "INSERT INTO auctions(seller_id,item_id,qty,start_price,min_step,buyout_price,reserve_price,created_at,ends_at,note) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (seller, item["id"], qty, start, max(1, start // 20), buyout, reserve, t, t + hours * 3600, note[:200]),
    ).lastrowid
    inventory.take_item(conn, seller, item["id"], qty, f"auction_escrow:{aid}")
    counters.bump(conn, seller, "auctions_created")
    return aid


def create_car(conn, seller: int, car_id: int, start: int, hours: int, buyout=None, reserve=None, note="", t=None) -> int:
    t = now() if t is None else int(t)
    require_user(conn, seller)
    reputation.require(conn, seller, "list")
    if hours not in AUCTION_HOURS:
        raise GameError("Длительность торгов: " + ", ".join(f"{h} ч" for h in AUCTION_HOURS))
    if start <= 0:
        raise GameError("Стартовая цена должна быть положительной.")
    if buyout is not None and buyout <= start:
        raise GameError("Цена выкупа должна быть выше стартовой.")
    if reserve is not None and reserve < start:
        raise GameError("Резервная цена не может быть ниже стартовой.")
    if reserve is not None and buyout is not None and reserve > buyout:
        raise GameError("Резервная цена не может быть выше цены выкупа.")
    car = cars.get(conn, car_id)
    if car is None or car["owner_id"] != seller:
        raise GameError("Это не твой автомобиль.")
    if car["status"] != "owned":
        raise GameError("Автомобиль занят (выставлен на продажу/аукцион).")
    if not car["tradable"]:
        raise GameError("Этот автомобиль нельзя продавать.")
    if conn.execute("SELECT COUNT(*) FROM auctions WHERE seller_id=? AND status='active'", (seller,)).fetchone()[0] >= AUCTION_MAX_ACTIVE:
        raise GameError(f"Одновременно можно держать не больше {AUCTION_MAX_ACTIVE} лотов.")
    if conn.execute("UPDATE cars SET status='auction' WHERE id=? AND owner_id=? AND status='owned'", (car_id, seller)).rowcount != 1:
        raise GameError("Автомобиль уже занят.")
    aid = conn.execute(
        "INSERT INTO auctions(seller_id,item_id,qty,start_price,min_step,buyout_price,reserve_price,created_at,ends_at,note,kind,car_id) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'car',?)",
        (seller, f"car:{car['model_id']}", 1, start, max(1, start // 20), buyout, reserve, t, t + hours * 3600, note[:200], car_id),
    ).lastrowid
    counters.bump(conn, seller, "auctions_created")
    return aid


def create_asset(conn, seller: int, asset_id: int, start: int, hours: int, buyout=None, reserve=None, note="", t=None) -> int:
    t = now() if t is None else int(t)
    require_user(conn, seller)
    reputation.require(conn, seller, "list")
    if hours not in AUCTION_HOURS:
        raise GameError("Длительность торгов: " + ", ".join(f"{h} ч" for h in AUCTION_HOURS))
    if start <= 0:
        raise GameError("Стартовая цена должна быть положительной.")
    if buyout is not None and buyout <= start:
        raise GameError("Цена выкупа должна быть выше стартовой.")
    if reserve is not None and reserve < start:
        raise GameError("Резервная цена не может быть ниже стартовой.")
    if reserve is not None and buyout is not None and reserve > buyout:
        raise GameError("Резервная цена не может быть выше цены выкупа.")
    a = assets.get(conn, asset_id)
    if a is None or a["owner_id"] != seller:
        raise GameError("Это не твой актив.")
    if a["status"] != "owned":
        raise GameError("Актив занят (объявление или аукцион).")
    if not a["tradable"]:
        raise GameError("Этот актив нельзя продавать.")
    if conn.execute("SELECT 1 FROM production_jobs WHERE asset_id=? AND status IN ('running','done')", (asset_id,)).fetchone():
        raise GameError("На заводе идёт производство или лежит неполученная продукция.")
    p = assets.pending(conn, a, t)
    if p["units"] > 0 or p["money"] > 0:
        raise GameError("Сначала собери накопленное.")
    if conn.execute("SELECT COUNT(*) FROM auctions WHERE seller_id=? AND status='active'", (seller,)).fetchone()[0] >= AUCTION_MAX_ACTIVE:
        raise GameError(f"Одновременно можно держать не больше {AUCTION_MAX_ACTIVE} лотов.")
    if conn.execute("UPDATE assets SET status='auction' WHERE id=? AND owner_id=? AND status='owned'", (asset_id, seller)).rowcount != 1:
        raise GameError("Актив уже занят.")
    aid = conn.execute(
        "INSERT INTO auctions(seller_id,item_id,qty,start_price,min_step,buyout_price,reserve_price,created_at,ends_at,note,kind,asset_id) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'asset',?)",
        (seller, f"asset:{a['type_id']}", 1, start, max(1, start // 20), buyout, reserve, t, t + hours * 3600, note[:200], asset_id),
    ).lastrowid
    counters.bump(conn, seller, "auctions_created")
    return aid


def _return_asset(conn, a) -> None:
    if a["kind"] == "asset":
        conn.execute("UPDATE assets SET status='owned' WHERE id=? AND status='auction'", (a["asset_id"],))
    elif a["kind"] == "car":
        conn.execute("UPDATE cars SET status='owned' WHERE id=? AND status='auction'", (a["car_id"],))
    else:
        inventory.add_item(conn, a["seller_id"], a["item_id"], a["qty"], f"auction_return:{a['id']}")


def _deliver_asset(conn, a, winner: int, price: int) -> None:
    if a["kind"] == "asset":
        t = now()
        if conn.execute("UPDATE assets SET owner_id=?, status='owned', acquired_at=?, last_claim=? WHERE id=? AND owner_id=? AND status='auction'",
                        (winner, t, t, a["asset_id"], a["seller_id"])).rowcount != 1:
            raise GameError("Состояние актива нарушено, операция отменена.")
        assets._log(conn, a["asset_id"], a["seller_id"], winner, "auction", price, f"лот #{a['id']}")
    elif a["kind"] == "car":
        cur = conn.execute("UPDATE cars SET owner_id=?, status='owned', acquired_at=? WHERE id=? AND owner_id=? AND status='auction'",
                           (winner, now(), a["car_id"], a["seller_id"]))
        if cur.rowcount != 1:
            raise GameError("Состояние автомобиля нарушено, операция отменена.")
        cars._log(conn, a["car_id"], a["seller_id"], winner, "auction", price, f"лот #{a['id']}")
    else:
        inventory.add_item(conn, winner, a["item_id"], a["qty"], f"auction_win:{a['id']}")


def _refund_top(conn, a, status: str, t: int, reason: str) -> None:
    if a["current_bidder"] is None:
        return
    cur = conn.execute("UPDATE bids SET status=?, closed_at=? WHERE auction_id=? AND status='active'", (status, t, a["id"]))
    if cur.rowcount != 1:
        raise GameError("Состояние ставок нарушено, операция отменена.")
    adjust(conn, a["current_bidder"], "balance", a["current_bid"], f"auction_refund:{a['id']}")


def bid(conn, uid: int, aid: int, amount: int, t=None, notes=None):
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    a = _active(conn, aid, t)
    if uid == a["seller_id"]:
        raise GameError("Нельзя делать ставки на собственный лот.")
    require_user(conn, uid)
    reputation.require(conn, uid, "bid")
    if a["buyout_price"] is not None and amount >= a["buyout_price"]:
        return buyout(conn, uid, aid, t, notes)
    need = min_next(a)
    if amount < need:
        raise GameError(f"Минимальная ставка: {money(need)}.")
    prev, prev_amount = a["current_bidder"], a["current_bid"]
    _refund_top(conn, a, "raised" if prev == uid else "outbid", t, "")
    adjust(conn, uid, "balance", -amount, f"auction_bid:{aid}")
    conn.execute("INSERT INTO bids(auction_id,user_id,amount,created_at) VALUES(?,?,?,?)", (aid, uid, amount, t))
    ends = t + AUCTION_SNIPE_EXTEND if a["ends_at"] - t <= AUCTION_SNIPE_WINDOW else a["ends_at"]
    conn.execute("UPDATE auctions SET current_bid=?, current_bidder=?, bid_count=bid_count+1, ends_at=? WHERE id=?",
                 (amount, uid, ends, aid))
    counters.bump(conn, uid, "bids_placed")
    if prev is not None and prev != uid:
        notes.append((prev, f"⚠️ Вашу ставку на лот #{aid} ({a['item_name']}) перебили: {money(amount)}. Деньги ({money(prev_amount)}) возвращены."))
    notes.append((a["seller_id"], f"💰 Новая ставка на лот #{aid} ({a['item_name']}): {money(amount)}."))
    if ends != a["ends_at"]:
        notes.append((a["seller_id"], f"⏱ Лот #{aid} продлён на {AUCTION_SNIPE_EXTEND // 60} мин. из-за поздней ставки."))
    return get(conn, aid)


def cancel_bid(conn, uid: int, aid: int, t=None, notes=None):
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    a = _active(conn, aid, t)
    if a["current_bidder"] != uid:
        raise GameError("У тебя нет действующей ставки на этом лоте (возможно, её уже перебили).")
    if a["ends_at"] - t <= AUCTION_BID_CANCEL_LOCK:
        raise GameError(f"За {AUCTION_BID_CANCEL_LOCK // 60} минут до конца торгов ставки отменять нельзя.")
    _refund_top(conn, a, "cancelled", t, "")
    conn.execute("UPDATE auctions SET current_bid=NULL, current_bidder=NULL WHERE id=?", (aid,))
    notes.append((a["seller_id"], f"ℹ️ Ставка на лот #{aid} ({a['item_name']}) отменена игроком. Действующих ставок нет."))
    return get(conn, aid)


def withdraw(conn, seller: int, aid: int, reason: str = "—", t=None, notes=None, forced_by=None):
    """Снять лот с торгов. Продавец: можно, если нет ставок или не достигнута резервная цена.
    forced_by — администрация (отмена в любом случае). Предмет возвращается, ставка возвращается."""
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    a = _active(conn, aid, t)
    if forced_by is None:
        if a["seller_id"] != seller:
            raise GameError("Это не твой лот.")
        if a["current_bidder"] is not None and (a["reserve_price"] is None or a["current_bid"] >= a["reserve_price"]):
            raise GameError("Лот нельзя снять: есть ставка, обязывающая к продаже (резервная цена не задана или достигнута).")
    cur = conn.execute("UPDATE auctions SET status='cancelled', ended_at=?, end_reason=? WHERE id=? AND status='active'", (t, reason[:200], aid))
    if cur.rowcount != 1:
        raise GameError("Лот уже завершён.")
    bidder = a["current_bidder"]
    _refund_top(conn, a, "refunded", t, reason)
    _return_asset(conn, a)
    who = "администрацией" if forced_by else "продавцом"
    if bidder is not None:
        notes.append((bidder, f"❌ Лот #{aid} ({a['item_name']}) снят {who}. Причина: {reason}. Ставка {money(a['current_bid'])} возвращена."))
    if forced_by:
        notes.append((a["seller_id"], f"❌ Ваш лот #{aid} ({a['item_name']}) снят администрацией. Причина: {reason}. Предмет возвращён."))
    return get(conn, aid)


def buyout(conn, uid: int, aid: int, t=None, notes=None):
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    a = _active(conn, aid, t)
    reputation.require(conn, uid, "bid")
    if a["buyout_price"] is None:
        raise GameError("У лота нет цены выкупа.")
    if uid == a["seller_id"]:
        raise GameError("Нельзя выкупить собственный лот.")
    price = a["buyout_price"]
    prev, prev_amount = a["current_bidder"], a["current_bid"]
    _refund_top(conn, a, "raised" if prev == uid else "outbid", t, "")
    adjust(conn, uid, "balance", -price, f"auction_bid:{aid}")
    conn.execute("INSERT INTO bids(auction_id,user_id,amount,created_at) VALUES(?,?,?,?)", (aid, uid, price, t))
    conn.execute("UPDATE auctions SET current_bid=?, current_bidder=?, bid_count=bid_count+1 WHERE id=?", (price, uid, aid))
    if prev is not None and prev != uid:
        notes.append((prev, f"⚠️ Лот #{aid} ({a['item_name']}) выкуплен другим игроком. Ваша ставка {money(prev_amount)} возвращена."))
    _finish(conn, get(conn, aid), t, notes)
    return get(conn, aid)


def _finish(conn, a, t: int, notes) -> None:
    aid = a["id"]
    reserve_ok = a["reserve_price"] is None or (a["current_bid"] or 0) >= a["reserve_price"]
    if a["current_bidder"] is not None and reserve_ok:
        price = a["current_bid"]
        fee = price * AUCTION_FEE_PCT // 100
        cur = conn.execute(
            "UPDATE auctions SET status='sold', ended_at=?, final_price=?, fee=?, winner_id=? WHERE id=? AND status='active'",
            (t, price, fee, a["current_bidder"], aid),
        )
        if cur.rowcount != 1:
            return
        conn.execute("UPDATE bids SET status='won', closed_at=? WHERE auction_id=? AND status='active'", (t, aid))
        adjust(conn, a["seller_id"], "balance", price - fee, f"auction_sale:{aid}")
        _deliver_asset(conn, a, a["current_bidder"], price)
        prev_max = conn.execute("SELECT COALESCE(MAX(final_price),0) FROM auctions WHERE status='sold' AND id<>?", (aid,)).fetchone()[0]
        if price >= NEWS_RECORD_MIN and price > prev_max:
            news.publish(conn, "record", f"💰 Новый рекорд аукциона: {price:,} G".replace(",", " "),
                         f"Лот #{aid}: {a['item_name']} × {a['qty']}. Продавец {a['seller_name'] or a['seller_id']}.", "auction", f"auction:{aid}", f"record_sale:{aid}")
            hall.add(conn, "record_sale", a["current_bidder"], f"Рекордная сделка: {a['item_name']}", f"куплено за {price:,} G".replace(",", " "), price, f"record_sale:{aid}")
        counters.bump(conn, a["seller_id"], "auctions_sold")
        counters.bump(conn, a["seller_id"], "auction_volume", price)
        counters.bump(conn, a["current_bidder"], "auctions_won")
        reputation.record_deal(conn, "auction", aid, a["seller_id"], a["current_bidder"], price, t, notes)
        pair = conn.execute(
            "SELECT COUNT(*) FROM auctions WHERE seller_id=? AND winner_id=? AND status='sold' AND ended_at>=?",
            (a["seller_id"], a["current_bidder"], t - 7 * 86400),
        ).fetchone()[0]
        if pair >= AUCTION_PAIR_FLAG:
            antifraud.raise_flag(conn, a["seller_id"], "auction_pair", "medium",
                                 f"{pair} продаж игроку {a['current_bidder']} за 7 дней (лот #{aid})", str(aid), t)
        notes.append((a["seller_id"], f"✅ Лот #{aid} ({a['item_name']}) продан за {money(price)}. Комиссия {AUCTION_FEE_PCT}%: {money(fee)}. Вам зачислено {money(price - fee)}."))
        notes.append((a["current_bidder"], f"🏆 Вы выиграли лот #{aid}: {a['item_name']} × {a['qty']} за {money(price)}. Предмет в инвентаре."))
        return
    cur = conn.execute("UPDATE auctions SET status='unsold', ended_at=?, end_reason=? WHERE id=? AND status='active'",
                       (t, "резервная цена не достигнута" if a["current_bidder"] is not None else "нет ставок", aid))
    if cur.rowcount != 1:
        return
    bidder = a["current_bidder"]
    _refund_top(conn, a, "refunded", t, "")
    _return_asset(conn, a)
    notes.append((a["seller_id"], f"ℹ️ Лот #{aid} ({a['item_name']}) завершён без продажи. Предмет возвращён."))
    if bidder is not None:
        notes.append((bidder, f"ℹ️ Лот #{aid}: резервная цена не достигнута. Ваша ставка {money(a['current_bid'])} возвращена."))


def settle_due(conn, t=None, notes=None):
    """Завершает все лоты, у которых вышло время. Безопасно вызывать сколько угодно раз."""
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    for r in conn.execute(f"{_SELECT} WHERE a.status='active' AND a.ends_at<=?", (t,)).fetchall():
        _finish(conn, r, t, notes)
    return notes


# ---------- выборки ----------
def active_page(conn, category: str = "all", sort: str = "end", page: int = 0, size: int = PAGE_SIZE, q=None, t=None):
    t = now() if t is None else int(t)
    where, args = ["a.status='active'", "a.ends_at>?"], [t]
    if category and category != "all":
        where.append(_CAT + "=?")
        args.append(category)
    if q:
        where.append("(ulower(" + _NAME + ") LIKE ? OR ulower(a.item_id) LIKE ?)")
        args += [f"%{q.strip().lower()}%"] * 2
    cond = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) {_FROM} WHERE {cond}", args).fetchone()[0]
    rows = conn.execute(f"{_SELECT} WHERE {cond} ORDER BY {SORTS.get(sort, SORTS['end'])} LIMIT ? OFFSET ?",
                        [*args, size, max(0, page) * size]).fetchall()
    return rows, total


def categories(conn, t=None):
    t = now() if t is None else int(t)
    return [r[0] for r in conn.execute(
        f"SELECT DISTINCT {_CAT} {_FROM} WHERE a.status='active' AND a.ends_at>? ORDER BY 1", (t,))]


def my_lots(conn, uid: int, limit: int = 10):
    return conn.execute(f"{_SELECT} WHERE a.seller_id=? ORDER BY (a.status='active') DESC, a.id DESC LIMIT ?", (uid, limit)).fetchall()


def my_bids(conn, uid: int):
    return conn.execute(f"{_SELECT} WHERE a.current_bidder=? AND a.status='active' ORDER BY a.ends_at", (uid,)).fetchall()


def history(conn, uid=None, limit: int = 10):
    if uid is None:
        return conn.execute(f"{_SELECT} WHERE a.status='sold' ORDER BY a.final_price DESC, a.id DESC LIMIT ?", (limit,)).fetchall()
    return conn.execute(
        f"{_SELECT} WHERE a.status<>'active' AND (a.seller_id=? OR a.winner_id=?) ORDER BY a.id DESC LIMIT ?", (uid, uid, limit)
    ).fetchall()


def bids_of(conn, aid: int, limit: int = 10):
    return conn.execute(
        "SELECT b.*, u.first_name FROM bids b LEFT JOIN users u ON u.user_id=b.user_id WHERE b.auction_id=? ORDER BY b.id DESC LIMIT ?",
        (aid, limit)).fetchall()
