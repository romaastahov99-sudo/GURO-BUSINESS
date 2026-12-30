"""Активы: добывающие предприятия, заводы, доходные объекты. Экземпляры уникальны (ID + серийный номер), серии могут быть
ограничены: счётчик minted только растёт, лимит обойти нельзя ни продажей, ни аукционом, ни повторным выпуском."""
import guro_game_vip as vip
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_hall as hall
import guro_game_inventory as inventory
import guro_game_news as news
import guro_game_reputation as reputation
from guro_game_data import ASSET_FEE_PCT, ASSET_MAX_LEVEL, ASSET_MAX_LISTINGS, ASSET_TYPES, PAGE_SIZE, RECIPES
from guro_game_data import ENERGY_TYPE_IDS
from guro_game_economy import add_money, now, require_user, spend_money

_ASSET = ("SELECT a.*, t.name AS type_name, t.category AS category, t.rarity AS rarity, t.limit_total AS limit_total, t.tradable AS tradable, "
          "t.price AS price, t.upkeep AS upkeep, t.output_item AS output_item, t.output_milli AS output_milli, "
          "t.income_per_hour AS income_per_hour, t.capacity_hours AS capacity_hours, u.first_name AS owner_name "
          "FROM assets a JOIN asset_types t ON t.id=a.type_id LEFT JOIN users u ON u.user_id=a.owner_id")


def seed(conn) -> None:
    for tid, name, cat, rarity, price, upkeep, item, milli, income, cap, limit, desc in ASSET_TYPES:
        conn.execute(
            "INSERT OR IGNORE INTO asset_types(id,name,category,rarity,description,image,price,upkeep,output_item,output_milli,income_per_hour,"
            "capacity_hours,limit_total,purchasable,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, name, cat, rarity, desc, f"asset_{tid}", price, upkeep, item, milli, income, cap, limit, 1 if price > 0 else 0, now()))


def atype(conn, type_id: str):
    return conn.execute("SELECT * FROM asset_types WHERE id=?", (type_id,)).fetchone()


def find_type(conn, token: str):
    row = atype(conn, token.strip().lower())
    if row:
        return row
    rows = conn.execute("SELECT * FROM asset_types WHERE ulower(name)=ulower(?)", (token.strip(),)).fetchall()
    return rows[0] if len(rows) == 1 else None


def get(conn, asset_id: int):
    return conn.execute(f"{_ASSET} WHERE a.id=?", (asset_id,)).fetchone()


def history(conn, asset_id: int, limit: int = 8):
    return conn.execute(
        "SELECT h.*, f.first_name AS from_name, t.first_name AS to_name FROM asset_history h LEFT JOIN users f ON f.user_id=h.from_id "
        "LEFT JOIN users t ON t.user_id=h.to_id WHERE h.asset_id=? ORDER BY h.id DESC LIMIT ?", (asset_id, limit)).fetchall()


def _plog(conn, uid, item, qty, asset_id, t):
    if qty > 0:
        conn.execute("INSERT INTO production_log(user_id,item_id,qty,asset_id,created_at) VALUES(?,?,?,?,?)", (uid, item, qty, asset_id, t))


def _log(conn, asset_id, from_id, to_id, kind, price=0, note=None):
    conn.execute("INSERT INTO asset_history(asset_id,from_id,to_id,kind,price,note,created_at) VALUES(?,?,?,?,?,?,?)",
                 (asset_id, from_id, to_id, kind, price, note, now()))


# ---------- параметры по уровню ----------
def level_mult(level: int) -> int:
    return 100 + 25 * (level - 1)          # % к выработке/доходу


def upkeep_eff(base: int, level: int) -> int:
    return base * (100 + 15 * (level - 1)) // 100


def upgrade_cost(price: int, level: int) -> int:
    return max(10_000, price // 5) * level


# ---------- выпуск ----------
def mint(conn, type_id: str, owner_id: int, source: str, price: int = 0, t=None) -> int:
    t = now() if t is None else int(t)
    ty = atype(conn, type_id)
    if ty is None:
        raise GameError("Тип актива не найден.")
    if not ty["enabled"]:
        raise GameError("Выпуск этого типа отключён.")
    require_user(conn, owner_id)
    cur = conn.execute("UPDATE asset_types SET minted=minted+1 WHERE id=? AND (limit_total IS NULL OR minted<limit_total)", (type_id,))
    if cur.rowcount != 1:
        raise GameError(f"Серия «{ty['name']}» полностью выпущена ({ty['limit_total']} из {ty['limit_total']}).")
    serial = conn.execute("SELECT minted FROM asset_types WHERE id=?", (type_id,)).fetchone()[0]
    asset_id = conn.execute("INSERT INTO assets(type_id,serial,owner_id,last_claim,source,acquired_at,created_at) VALUES(?,?,?,?,?,?,?)",
                            (type_id, serial, owner_id, t, source, t, t)).lastrowid
    _log(conn, asset_id, None, owner_id, "mint", price, source)
    if ty["limit_total"] is not None:
        owner = conn.execute("SELECT first_name FROM users WHERE user_id=?", (owner_id,)).fetchone()[0] or "Игрок"
        news.publish(conn, "record", f"🏭 {ty['name']} №{serial}/{ty['limit_total']} обрёл владельца", f"Владелец: {owner}. Осталось в серии: {ty['limit_total'] - serial}.",
                     f"asset_{type_id}", f"asset:{asset_id}", f"amint:{asset_id}")
        if serial == ty["limit_total"]:
            news.publish(conn, "record", f"🚫 Свободных «{ty['name']}» больше нет", f"Все {ty['limit_total']} экземпляров серии выпущены. Теперь — только рынок и аукцион.",
                         f"asset_{type_id}", f"asset_type:{type_id}", f"asoldout:{type_id}")
        if serial == 1:
            hall.add(conn, "unique_car", owner_id, f"Первый владелец актива «{ty['name']}»", f"получил экземпляр №1 серии «{ty['name']}»", None, f"asset1:{type_id}")
    return asset_id


def shop_page(conn, category="all", page=0, size=PAGE_SIZE):
    where = ["t.purchasable=1", "t.enabled=1", "(t.limit_total IS NULL OR t.minted<t.limit_total)"]
    args = []
    if category == "energy":
        where.append("t.id IN (" + ",".join("?" * len(ENERGY_TYPE_IDS)) + ")")
        args.extend(ENERGY_TYPE_IDS)
    elif category != "all":
        where.append("t.category=?")
        args.append(category)
    cond = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM asset_types t WHERE {cond}", args).fetchone()[0]
    rows = conn.execute(f"SELECT * FROM asset_types t WHERE {cond} ORDER BY t.price, t.id LIMIT ? OFFSET ?", [*args, size, page * size]).fetchall()
    return rows, total


def buy_new(conn, uid: int, type_id: str) -> int:
    ty = atype(conn, type_id)
    if ty is None or not ty["purchasable"] or not ty["enabled"]:
        raise GameError("Этот актив не продаётся.")
    if ty["limit_total"] is not None and ty["minted"] >= ty["limit_total"]:
        raise GameError(f"«{ty['name']}»: все экземпляры уже проданы. Ищи на рынке и аукционе.")
    spend_money(conn, uid, ty["price"], f"asset_buy:{type_id}")
    aid = mint(conn, type_id, uid, "Первая продажа", ty["price"])
    counters.bump(conn, uid, "assets_bought")
    return aid


def my_assets(conn, uid: int, page=0, size=PAGE_SIZE):
    total = conn.execute("SELECT COUNT(*) FROM assets WHERE owner_id=?", (uid,)).fetchone()[0]
    rows = conn.execute(f"{_ASSET} WHERE a.owner_id=? ORDER BY t.price DESC, a.id LIMIT ? OFFSET ?", (uid, size, page * size)).fetchall()
    return rows, total


def portfolio_value(conn, uid: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(t.price),0) FROM assets a JOIN asset_types t ON t.id=a.type_id WHERE a.owner_id=?", (uid,)).fetchone()[0]


# ---------- добыча и доход ----------
def pending(conn, asset, t=None) -> dict:
    t = now() if t is None else int(t)
    elapsed = max(0, t - asset["last_claim"])
    secs = min(elapsed, asset["capacity_hours"] * 3600)
    mult = level_mult(asset["level"])
    units = asset["output_milli"] * mult // 100 * secs // 3600 // 1000 if asset["category"] == "extractor" else 0
    gross = asset["income_per_hour"] * mult // 100 * secs // 3600 if asset["category"] in ("income", "estate") else 0
    upkeep = upkeep_eff(asset["upkeep"], asset["level"]) * secs // 3600 if asset["category"] != "factory" else 0
    return {"secs": secs, "units": units, "money": gross, "upkeep": upkeep, "full": elapsed >= asset["capacity_hours"] * 3600}


def _own_free(conn, uid: int, asset_id: int):
    a = get(conn, asset_id)
    if a is None or a["owner_id"] != uid:
        raise GameError("Это не твой актив.")
    if a["status"] != "owned":
        raise GameError("Актив занят (объявление или аукцион).")
    return a


def collect(conn, uid: int, asset_id: int, t=None) -> dict:
    t = now() if t is None else int(t)
    a = _own_free(conn, uid, asset_id)
    if a["category"] == "factory":
        raise GameError("Завод ничего не копит сам — запусти производство.")
    p = pending(conn, a, t)
    if p["units"] <= 0 and p["money"] <= 0:
        raise GameError("Пока нечего собирать.")
    if a["category"] == "extractor":
        if p["upkeep"]:
            spend_money(conn, uid, p["upkeep"], f"asset_upkeep:{asset_id}")
        inventory.add_item(conn, uid, a["output_item"], p["units"], f"asset_output:{asset_id}")
        counters.bump(conn, uid, f"asset_out:{a['output_item']}", p["units"])
        _plog(conn, uid, a["output_item"], p["units"], asset_id, t)
    else:
        add_money(conn, uid, p["money"], f"asset_income:{asset_id}")
        if p["upkeep"]:
            spend_money(conn, uid, p["upkeep"], f"asset_upkeep:{asset_id}")
        counters.bump(conn, uid, "asset_income", p["money"] - p["upkeep"])
    if conn.execute("UPDATE assets SET last_claim=? WHERE id=? AND last_claim=?", (t, asset_id, a["last_claim"])).rowcount != 1:
        raise GameError("Актив уже собран.")
    return p


def upgrade(conn, uid: int, asset_id: int, t=None) -> int:
    t = now() if t is None else int(t)
    a = _own_free(conn, uid, asset_id)
    if a["level"] >= ASSET_MAX_LEVEL:
        raise GameError("Достигнут максимальный уровень.")
    if a["category"] == "factory":
        if conn.execute("SELECT 1 FROM production_jobs WHERE asset_id=? AND status='running'", (asset_id,)).fetchone():
            raise GameError("Дождись завершения производства.")
    else:
        p = pending(conn, a, t)
        if p["units"] > 0 or p["money"] > 0:
            raise GameError("Сначала собери накопленное, потом улучшай.")
    cost = upgrade_cost(a["price"], a["level"])
    spend_money(conn, uid, cost, f"asset_upgrade:{asset_id}")
    if conn.execute("UPDATE assets SET level=level+1, last_claim=? WHERE id=? AND level=?", (t, asset_id, a["level"])).rowcount != 1:
        raise GameError("Актив уже улучшен.")
    _log(conn, asset_id, uid, uid, "upgrade", cost, f"уровень {a['level'] + 1}")
    return a["level"] + 1


# ---------- производство ----------
def recipes_for(type_id: str):
    return {rid: r for rid, r in RECIPES.items() if type_id in r[0]}


def job_seconds(minutes: int, runs: int, level: int) -> int:
    return minutes * 60 * runs * 100 // (100 + 10 * (level - 1))


def jobs_of(conn, asset_id: int):
    return conn.execute("SELECT * FROM production_jobs WHERE asset_id=? AND status IN ('running','done') ORDER BY id", (asset_id,)).fetchall()


def start_job(conn, uid: int, asset_id: int, recipe_id: str, runs: int, t=None) -> int:
    t = now() if t is None else int(t)
    a = _own_free(conn, uid, asset_id)
    if a["category"] != "factory":
        raise GameError("Производство есть только на заводах.")
    rec = RECIPES.get(recipe_id)
    if rec is None or a["type_id"] not in rec[0]:
        raise GameError("Этот завод не умеет производить это.")
    if not 1 <= runs <= 50:
        raise GameError("Запусков за раз: от 1 до 50.")
    busy = conn.execute("SELECT COUNT(*) FROM production_jobs WHERE asset_id=? AND status IN ('running','done')", (asset_id,)).fetchone()[0]
    if busy >= a["level"]:
        raise GameError(f"Все линии заняты ({busy}/{a['level']}). Забери готовое или улучшай завод.")
    spend_money(conn, uid, upkeep_eff(a["upkeep"], a["level"]) * runs, f"production_cost:{asset_id}")
    for item, qty in rec[1].items():
        inventory.take_item(conn, uid, item, qty * runs, f"production_input:{asset_id}")
    jid = conn.execute("INSERT INTO production_jobs(asset_id,user_id,recipe,runs,started_at,finish_at) VALUES(?,?,?,?,?,?)",
                       (asset_id, uid, recipe_id, runs, t, t + job_seconds(rec[3], runs, a["level"]) * 100 // (100 + vip.perks(vip.level_of(conn, uid))["production"]))).lastrowid
    counters.bump(conn, uid, "production_runs", runs)
    return jid


def collect_jobs(conn, uid: int, asset_id: int, t=None) -> list:
    """Забирает готовую продукцию. Каждая работа закрывается условным UPDATE — повторно не выдаётся."""
    t = now() if t is None else int(t)
    a = get(conn, asset_id)
    if a is None or a["owner_id"] != uid:
        raise GameError("Это не твой актив.")
    out = []
    for j in conn.execute("SELECT * FROM production_jobs WHERE asset_id=? AND status='running' AND finish_at<=?", (asset_id, t)).fetchall():
        if conn.execute("UPDATE production_jobs SET status='collected', collected_at=? WHERE id=? AND status='running'", (t, j["id"])).rowcount != 1:
            continue
        for item, qty in RECIPES[j["recipe"]][2].items():
            if item == "G":                                     # розничная выручка АЗС
                add_money(conn, uid, qty * j["runs"], f"production_revenue:{asset_id}")
            else:
                inventory.add_item(conn, uid, item, qty * j["runs"], f"production_output:{asset_id}")
                _plog(conn, uid, item, qty * j["runs"], asset_id, t)
            out.append((item, qty * j["runs"]))
    if not out:
        raise GameError("Готовой продукции пока нет.")
    return out


# ---------- передача и рынок ----------
def transfer(conn, from_id: int, to_id: int, asset_id: int, t=None):
    t = now() if t is None else int(t)
    if from_id == to_id:
        raise GameError("Нельзя передать актив самому себе.")
    a = _own_free(conn, from_id, asset_id)
    if not a["tradable"]:
        raise GameError("Этот актив нельзя передавать.")
    if conn.execute("SELECT 1 FROM users WHERE user_id=?", (to_id,)).fetchone() is None:
        raise GameError("Получатель не зарегистрирован в игре.")
    if conn.execute("SELECT 1 FROM production_jobs WHERE asset_id=? AND status IN ('running','done')", (asset_id,)).fetchone():
        raise GameError("На заводе идёт производство или лежит неполученная продукция.")
    p = pending(conn, a, t)
    if p["units"] > 0 or p["money"] > 0:
        raise GameError("Сначала собери накопленное.")
    if conn.execute("UPDATE assets SET owner_id=?, acquired_at=?, last_claim=? WHERE id=? AND owner_id=? AND status='owned'", (to_id, now(), now(), asset_id, from_id)).rowcount != 1:
        raise GameError("Актив уже недоступен.")
    _log(conn, asset_id, from_id, to_id, "transfer")
    return get(conn, asset_id)


def list_asset(conn, seller: int, asset_id: int, price: int, t=None) -> int:
    t = now() if t is None else int(t)
    reputation.require(conn, seller, "list")
    a = _own_free(conn, seller, asset_id)
    if not a["tradable"]:
        raise GameError("Этот актив нельзя продавать.")
    if price <= 0:
        raise GameError("Цена должна быть положительной.")
    if conn.execute("SELECT 1 FROM production_jobs WHERE asset_id=? AND status IN ('running','done')", (asset_id,)).fetchone():
        raise GameError("На заводе идёт производство или лежит неполученная продукция.")
    p = pending(conn, a, t)
    if p["units"] > 0 or p["money"] > 0:
        raise GameError("Сначала собери накопленное.")
    if conn.execute("SELECT COUNT(*) FROM asset_listings WHERE seller_id=? AND status='active'", (seller,)).fetchone()[0] >= ASSET_MAX_LISTINGS:
        raise GameError(f"Одновременно можно держать не больше {ASSET_MAX_LISTINGS} объявлений.")
    if conn.execute("UPDATE assets SET status='listed' WHERE id=? AND owner_id=? AND status='owned'", (asset_id, seller)).rowcount != 1:
        raise GameError("Актив уже занят.")
    return conn.execute("INSERT INTO asset_listings(asset_id,seller_id,price,created_at) VALUES(?,?,?,?)", (asset_id, seller, price, now())).lastrowid


def cancel_listing(conn, seller: int, listing_id: int) -> None:
    row = conn.execute("SELECT * FROM asset_listings WHERE id=?", (listing_id,)).fetchone()
    if row is None or row["seller_id"] != seller:
        raise GameError("Объявление не найдено.")
    if conn.execute("UPDATE asset_listings SET status='cancelled', closed_at=? WHERE id=? AND status='active'", (now(), listing_id)).rowcount != 1:
        raise GameError("Объявление уже закрыто.")
    conn.execute("UPDATE assets SET status='owned' WHERE id=? AND status='listed'", (row["asset_id"],))


def buy_listing(conn, buyer: int, listing_id: int):
    reputation.require(conn, buyer, "bid")
    row = conn.execute("SELECT * FROM asset_listings WHERE id=?", (listing_id,)).fetchone()
    if row is None or row["status"] != "active":
        raise GameError("Объявление уже закрыто или актив продан.")
    if row["seller_id"] == buyer:
        raise GameError("Нельзя купить собственный актив.")
    fee = row["price"] * ASSET_FEE_PCT // 100
    if conn.execute("UPDATE asset_listings SET status='sold', buyer_id=?, fee=?, closed_at=? WHERE id=? AND status='active'", (buyer, fee, now(), listing_id)).rowcount != 1:
        raise GameError("Объявление уже закрыто или актив продан.")
    spend_money(conn, buyer, row["price"], f"asset_buy_market:{listing_id}")
    if row["price"] - fee > 0:
        add_money(conn, row["seller_id"], row["price"] - fee, f"asset_sale:{listing_id}")
    t = now()
    if conn.execute("UPDATE assets SET owner_id=?, status='owned', acquired_at=?, last_claim=? WHERE id=? AND owner_id=? AND status='listed'", (buyer, t, t, row["asset_id"], row["seller_id"])).rowcount != 1:
        raise GameError("Состояние актива нарушено, покупка отменена.")
    _log(conn, row["asset_id"], row["seller_id"], buyer, "sale", row["price"], f"объявление #{listing_id}")
    counters.bump(conn, buyer, "assets_bought")
    reputation.record_deal(conn, "asset", listing_id, row["seller_id"], buyer, row["price"], t)
    return get(conn, row["asset_id"]), row


def listings_page(conn, category="all", page=0, size=PAGE_SIZE):
    where, args = ["l.status='active'"], []
    if category != "all":
        where.append("t.category=?")
        args.append(category)
    cond = " AND ".join(where)
    base = "FROM asset_listings l JOIN assets a ON a.id=l.asset_id JOIN asset_types t ON t.id=a.type_id LEFT JOIN users u ON u.user_id=l.seller_id"
    total = conn.execute(f"SELECT COUNT(*) {base} WHERE {cond}", args).fetchone()[0]
    rows = conn.execute(f"SELECT l.id AS listing_id, l.price AS price, l.seller_id AS seller_id, u.first_name AS seller_name, a.id AS asset_id, a.serial AS serial, "
                        f"a.level AS level, t.name AS type_name, t.rarity AS rarity, t.limit_total AS limit_total, t.id AS type_id {base} WHERE {cond} "
                        f"ORDER BY l.price LIMIT ? OFFSET ?", [*args, size, page * size]).fetchall()
    return rows, total


def my_listings(conn, uid: int):
    return conn.execute("SELECT l.*, t.name AS type_name, a.serial AS serial FROM asset_listings l JOIN assets a ON a.id=l.asset_id JOIN asset_types t ON t.id=a.type_id "
                        "WHERE l.seller_id=? AND l.status='active' ORDER BY l.id DESC", (uid,)).fetchall()


def registry(conn):
    out = []
    for t in conn.execute("SELECT * FROM asset_types WHERE limit_total IS NOT NULL ORDER BY price DESC, id").fetchall():
        owners = conn.execute("SELECT a.id, a.serial, a.status, a.level, a.owner_id, u.first_name FROM assets a LEFT JOIN users u ON u.user_id=a.owner_id WHERE a.type_id=? ORDER BY a.serial", (t["id"],)).fetchall()
        out.append((t, owners))
    return out


def create_income_type(conn, type_id, name, rarity, price, upkeep, income, limit):
    if atype(conn, type_id):
        raise GameError("Тип с таким ID уже есть.")
    conn.execute("INSERT INTO asset_types(id,name,category,rarity,image,price,upkeep,income_per_hour,limit_total,purchasable,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (type_id, name, "income", rarity, f"asset_{type_id}", price, upkeep, income, limit, 1 if price > 0 else 0, now()))
