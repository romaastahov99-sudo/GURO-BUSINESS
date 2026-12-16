"""Автомобили: модели (каталог), экземпляры с уникальным ID и серийным номером, история владельцев,
рынок с фиксированной ценой. Выпуск лимитированных серий строго ограничен счётчиком minted (он только растёт)."""
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_hall as hall
import guro_game_news as news
import guro_game_reputation as reputation
from guro_game_data import CAR_FEE_PCT, CAR_MAX_LISTINGS, CAR_MODELS, PAGE_SIZE
from guro_game_economy import add_money, adjust, now, require_user, spend_money

RARITY_ORDER = ("common", "uncommon", "rare", "epic", "legendary", "mythic", "secret")
SORTS = {"price": "m.price ASC, m.id", "price_desc": "m.price DESC, m.id", "speed": "m.speed DESC, m.id", "rarity": "m.market_value ASC, m.id"}
_CAR = ("SELECT c.*, m.name AS model_name, m.class AS class, m.rarity AS rarity, m.speed AS speed, m.market_value AS market_value, "
        "m.limit_total AS limit_total, m.tradable AS tradable, m.release_year AS release_year, u.first_name AS owner_name "
        "FROM cars c JOIN car_models m ON m.id=c.model_id LEFT JOIN users u ON u.user_id=c.owner_id")


def seed(conn) -> None:
    for mid, name, cls, rarity, price, value, speed, limit, desc in CAR_MODELS:
        conn.execute(
            "INSERT OR IGNORE INTO car_models(id,name,class,rarity,price,market_value,speed,description,image,limit_total,purchasable,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, name, cls, rarity, price, value, speed, desc, f"car_{mid}", limit, 1 if price > 0 else 0, now()),
        )


def model(conn, model_id: str):
    return conn.execute("SELECT * FROM car_models WHERE id=?", (model_id,)).fetchone()


def find_model(conn, token: str):
    row = model(conn, token.strip().lower())
    if row:
        return row
    rows = conn.execute("SELECT * FROM car_models WHERE ulower(name)=ulower(?)", (token.strip(),)).fetchall()
    return rows[0] if len(rows) == 1 else None


def get(conn, car_id: int):
    return conn.execute(f"{_CAR} WHERE c.id=?", (car_id,)).fetchone()


def history(conn, car_id: int, limit: int = 10):
    return conn.execute(
        "SELECT h.*, f.first_name AS from_name, t.first_name AS to_name FROM car_history h "
        "LEFT JOIN users f ON f.user_id=h.from_id LEFT JOIN users t ON t.user_id=h.to_id WHERE h.car_id=? ORDER BY h.id DESC LIMIT ?",
        (car_id, limit)).fetchall()


def _log(conn, car_id, from_id, to_id, kind, price=0, note=None):
    conn.execute("INSERT INTO car_history(car_id,from_id,to_id,kind,price,note,created_at) VALUES(?,?,?,?,?,?,?)",
                 (car_id, from_id, to_id, kind, price, note, now()))


def mint(conn, model_id: str, owner_id: int, source: str, price: int = 0) -> int:
    """Создаёт экземпляр. Для лимитированной серии счётчик minted растёт атомарно и никогда не уменьшается:
    шестой экземпляр «пятёрки» создать нельзя ни при каких обстоятельствах."""
    m = model(conn, model_id)
    if m is None:
        raise GameError("Модель не найдена.")
    if not m["enabled"]:
        raise GameError("Выпуск этой модели отключён.")
    require_user(conn, owner_id)
    cur = conn.execute(
        "UPDATE car_models SET minted=minted+1 WHERE id=? AND (limit_total IS NULL OR minted<limit_total)", (model_id,))
    if cur.rowcount != 1:
        raise GameError(f"Серия «{m['name']}» полностью выпущена ({m['limit_total']} из {m['limit_total']}).")
    serial = conn.execute("SELECT minted FROM car_models WHERE id=?", (model_id,)).fetchone()[0]
    t = now()
    car_id = conn.execute("INSERT INTO cars(model_id,serial,owner_id,source,acquired_at,created_at) VALUES(?,?,?,?,?,?)",
                          (model_id, serial, owner_id, source, t, t)).lastrowid
    _log(conn, car_id, None, owner_id, "mint", price, source)
    if m["limit_total"] is not None:
        owner = conn.execute("SELECT first_name FROM users WHERE user_id=?", (owner_id,)).fetchone()[0] or "Игрок"
        news.publish(conn, "car", f"🚗 Выпущен экземпляр {m['name']} №{serial}/{m['limit_total']}",
                     f"Новый владелец: {owner}. Осталось в серии: {m['limit_total'] - serial}.", f"car_{model_id}", f"car:{car_id}", f"mint:{car_id}")
    return car_id


# ---------- салон ----------
def salon_page(conn, rarity="all", sort="price", page=0, size=PAGE_SIZE, q=None, max_price=None):
    where, args = ["m.purchasable=1", "m.enabled=1"], []
    if rarity != "all":
        where.append("m.rarity=?")
        args.append(rarity)
    if q:
        where.append("(ulower(m.name) LIKE ? OR ulower(m.id) LIKE ?)")
        args += [f"%{q.strip().lower()}%"] * 2
    if max_price:
        where.append("m.price<=?")
        args.append(max_price)
    cond = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM car_models m WHERE {cond}", args).fetchone()[0]
    rows = conn.execute(f"SELECT * FROM car_models m WHERE {cond} ORDER BY {SORTS.get(sort, SORTS['price'])} LIMIT ? OFFSET ?",
                        [*args, size, max(0, page) * size]).fetchall()
    return rows, total


def buy_new(conn, uid: int, model_id: str) -> int:
    m = model(conn, model_id)
    if m is None or not m["purchasable"] or not m["enabled"]:
        raise GameError("Эта модель не продаётся в салоне.")
    spend_money(conn, uid, m["price"], f"car_buy:{model_id}")
    car_id = mint(conn, model_id, uid, "Автосалон", m["price"])
    counters.bump(conn, uid, "cars_bought")
    return car_id


# ---------- коллекция ----------
def my_cars(conn, uid: int, page=0, size=PAGE_SIZE):
    total = conn.execute("SELECT COUNT(*) FROM cars WHERE owner_id=?", (uid,)).fetchone()[0]
    rows = conn.execute(f"{_CAR} WHERE c.owner_id=? ORDER BY c.model_id='guro_one' DESC, m.market_value DESC, c.id LIMIT ? OFFSET ?",
                        (uid, size, page * size)).fetchall()
    return rows, total


def collection_value(conn, uid: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(m.market_value),0) FROM cars c JOIN car_models m ON m.id=c.model_id WHERE c.owner_id=?", (uid,)).fetchone()[0]


def _own_free(conn, uid: int, car_id: int):
    car = get(conn, car_id)
    if car is None or car["owner_id"] != uid:
        raise GameError("Это не твой автомобиль.")
    if car["status"] != "owned":
        raise GameError("Автомобиль занят (выставлен на продажу/аукцион).")
    return car


def transfer(conn, from_id: int, to_id: int, car_id: int, key=None, kind="transfer", price=0):
    if from_id == to_id:
        raise GameError("Нельзя передать автомобиль самому себе.")
    car = _own_free(conn, from_id, car_id)
    if not car["tradable"]:
        raise GameError("Этот автомобиль нельзя передавать.")
    if conn.execute("SELECT 1 FROM users WHERE user_id=?", (to_id,)).fetchone() is None:
        raise GameError("Получатель не зарегистрирован в игре.")
    cur = conn.execute("UPDATE cars SET owner_id=?, acquired_at=? WHERE id=? AND owner_id=? AND status='owned'", (to_id, now(), car_id, from_id))
    if cur.rowcount != 1:
        raise GameError("Автомобиль уже недоступен.")
    _log(conn, car_id, from_id, to_id, kind, price)
    return get(conn, car_id)


# ---------- рынок (фиксированная цена) ----------
def list_car(conn, seller: int, car_id: int, price: int) -> int:
    reputation.require(conn, seller, "list")
    car = _own_free(conn, seller, car_id)
    if not car["tradable"]:
        raise GameError("Этот автомобиль нельзя продавать.")
    if price <= 0:
        raise GameError("Цена должна быть положительной.")
    if conn.execute("SELECT COUNT(*) FROM car_listings WHERE seller_id=? AND status='active'", (seller,)).fetchone()[0] >= CAR_MAX_LISTINGS:
        raise GameError(f"Одновременно можно держать не больше {CAR_MAX_LISTINGS} объявлений.")
    cur = conn.execute("UPDATE cars SET status='listed' WHERE id=? AND owner_id=? AND status='owned'", (car_id, seller))
    if cur.rowcount != 1:
        raise GameError("Автомобиль уже занят.")
    return conn.execute("INSERT INTO car_listings(car_id,seller_id,price,created_at) VALUES(?,?,?,?)", (car_id, seller, price, now())).lastrowid


def cancel_listing(conn, seller: int, listing_id: int):
    row = conn.execute("SELECT * FROM car_listings WHERE id=?", (listing_id,)).fetchone()
    if row is None or row["seller_id"] != seller:
        raise GameError("Объявление не найдено.")
    if conn.execute("UPDATE car_listings SET status='cancelled', closed_at=? WHERE id=? AND status='active'", (now(), listing_id)).rowcount != 1:
        raise GameError("Объявление уже закрыто.")
    conn.execute("UPDATE cars SET status='owned' WHERE id=? AND status='listed'", (row["car_id"],))


def buy_listing(conn, buyer: int, listing_id: int):
    reputation.require(conn, buyer, "bid")
    row = conn.execute("SELECT * FROM car_listings WHERE id=?", (listing_id,)).fetchone()
    if row is None or row["status"] != "active":
        raise GameError("Объявление уже закрыто или автомобиль продан.")
    if row["seller_id"] == buyer:
        raise GameError("Нельзя купить собственный автомобиль.")
    fee = row["price"] * CAR_FEE_PCT // 100
    cur = conn.execute("UPDATE car_listings SET status='sold', buyer_id=?, fee=?, closed_at=? WHERE id=? AND status='active'", (buyer, fee, now(), listing_id))
    if cur.rowcount != 1:
        raise GameError("Объявление уже закрыто или автомобиль продан.")
    spend_money(conn, buyer, row["price"], f"car_buy_market:{listing_id}")
    if row["price"] - fee > 0:
        add_money(conn, row["seller_id"], row["price"] - fee, f"car_sale:{listing_id}")
    cur = conn.execute("UPDATE cars SET owner_id=?, status='owned', acquired_at=? WHERE id=? AND owner_id=? AND status='listed'", (buyer, now(), row["car_id"], row["seller_id"]))
    if cur.rowcount != 1:
        raise GameError("Состояние автомобиля нарушено, покупка отменена.")
    _log(conn, row["car_id"], row["seller_id"], buyer, "sale", row["price"], f"объявление #{listing_id}")
    counters.bump(conn, buyer, "cars_bought")
    counters.bump(conn, row["seller_id"], "cars_sold")
    reputation.record_deal(conn, "car", listing_id, row["seller_id"], buyer, row["price"])
    return get(conn, row["car_id"]), row


def listings_page(conn, rarity="all", sort="price", page=0, size=PAGE_SIZE, q=None):
    where, args = ["l.status='active'"], []
    if rarity != "all":
        where.append("m.rarity=?")
        args.append(rarity)
    if q:
        where.append("(ulower(m.name) LIKE ? OR ulower(m.id) LIKE ?)")
        args += [f"%{q.strip().lower()}%"] * 2
    cond = " AND ".join(where)
    order = {"price": "l.price ASC", "price_desc": "l.price DESC", "new": "l.id DESC"}.get(sort, "l.price ASC")
    base = "FROM car_listings l JOIN cars c ON c.id=l.car_id JOIN car_models m ON m.id=c.model_id LEFT JOIN users u ON u.user_id=l.seller_id"
    total = conn.execute(f"SELECT COUNT(*) {base} WHERE {cond}", args).fetchone()[0]
    rows = conn.execute(f"SELECT l.id AS listing_id, l.price AS price, l.seller_id AS seller_id, u.first_name AS seller_name, c.id AS car_id, c.serial AS serial, "
                        f"m.name AS model_name, m.rarity AS rarity, m.limit_total AS limit_total, m.id AS model_id {base} WHERE {cond} ORDER BY {order} LIMIT ? OFFSET ?",
                        [*args, size, page * size]).fetchall()
    return rows, total


def my_listings(conn, uid: int):
    return conn.execute("SELECT l.*, m.name AS model_name, c.serial AS serial FROM car_listings l JOIN cars c ON c.id=l.car_id JOIN car_models m ON m.id=c.model_id "
                        "WHERE l.seller_id=? AND l.status='active' ORDER BY l.id DESC", (uid,)).fetchall()


# ---------- реестр лимитированных серий ----------
def registry(conn):
    models = conn.execute("SELECT * FROM car_models WHERE limit_total IS NOT NULL ORDER BY market_value DESC").fetchall()
    out = []
    for m in models:
        owners = conn.execute("SELECT c.id, c.serial, c.status, c.owner_id, u.first_name FROM cars c LEFT JOIN users u ON u.user_id=c.owner_id WHERE c.model_id=? ORDER BY c.serial", (m["id"],)).fetchall()
        out.append((m, owners))
    return out


def stats(conn, uid: int) -> dict:
    return {"count": conn.execute("SELECT COUNT(*) FROM cars WHERE owner_id=?", (uid,)).fetchone()[0],
            "value": collection_value(conn, uid)}


# ---------- админ-инструменты (права проверяет admin.service) ----------
def create_model(conn, model_id, name, cls, rarity, price, value, speed, limit):
    if model(conn, model_id):
        raise GameError("Модель с таким ID уже есть.")
    if rarity not in RARITY_ORDER:
        raise GameError("Редкость: " + ", ".join(RARITY_ORDER))
    conn.execute("INSERT INTO car_models(id,name,class,rarity,price,market_value,speed,image,limit_total,purchasable,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (model_id, name, cls, rarity, price, value, speed, f"car_{model_id}", limit, 1 if price > 0 else 0, now()))
