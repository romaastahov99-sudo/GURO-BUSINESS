"""Все административные операции. Каждая: проверка прав → действие → запись в admin_log (append-only)."""
import json

import guro_game_credits as credits
import guro_game_seasons as seasons
import guro_game_vip as vip_svc
from guro_errors import GameError
from guro_fmt import money
import guro_game_antifraud as antifraud
import guro_game_assets as assets
import guro_game_auction as auction
import guro_game_cars as cars
import guro_game_catalog as catalog
import guro_game_contracts as contracts
import guro_game_corps as corps
import guro_game_events as events
import guro_game_inventory as inventory
import guro_game_levels as levels
import guro_game_market as market
import guro_game_news as news
import guro_game_penalties as penalties
import guro_game_reputation as reputation
import guro_game_settings as settings
import guro_game_travel as travel
from guro_game_data import ADMIN_CONFIRM_TTL, ADMIN_MAX_AMOUNT, BUSINESSES, PENALTY_KINDS
from guro_game_economy import adjust, get_user, new_op_id, now, require_user
import guro_admin_history as history
import guro_admin_perms as perms


# ---------- журнал ----------
def log(conn, admin_id, role, action, target=None, obj=None, old=None, new=None, reason=None, op_id=None):
    op = op_id or new_op_id()
    conn.execute(
        "INSERT INTO admin_log(op_id,admin_id,role,action,target_id,object,old_value,new_value,reason,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (op, admin_id, role, action, target, obj, None if old is None else str(old), None if new is None else str(new),
         reason or "—", now()),
    )
    return op


def admin_log_page(conn, admin_id, page=0, size=8):
    perms.require(conn, admin_id, "adminlog")
    rows = conn.execute("SELECT * FROM admin_log ORDER BY id DESC LIMIT ? OFFSET ?", (size, page * size)).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM admin_log").fetchone()[0]
    return rows, total


# ---------- поиск и карточка ----------
def find_players(conn, admin_id, query: str, limit=8):
    perms.require(conn, admin_id, "player.view")
    q = query.strip().lstrip("@")
    if not q:
        raise GameError("Укажи Telegram ID, @username или имя.")
    if q.isdigit():
        rows = conn.execute("SELECT * FROM users WHERE user_id=?", (int(q),)).fetchall()
        if rows:
            return rows
    like = f"%{q.lower()}%"
    return conn.execute(
        "SELECT * FROM users WHERE ulower(username) LIKE ? OR ulower(first_name) LIKE ? ORDER BY last_seen DESC LIMIT ?",
        (like, like, limit),
    ).fetchall()


def recent_players(conn, admin_id, limit=8):
    perms.require(conn, admin_id, "player.view")
    return conn.execute("SELECT * FROM users ORDER BY last_seen DESC, user_id DESC LIMIT ?", (limit,)).fetchall()


def player_card(conn, admin_id, uid):
    perms.require(conn, admin_id, "player.view")
    user = require_user(conn, uid)
    inv = inventory.list_items(conn, uid)
    biz = conn.execute("SELECT name, COUNT(*) c FROM businesses WHERE user_id=? GROUP BY name", (uid,)).fetchall()
    return {
        "user": user,
        "role": perms.role_of(conn, uid),
        "items": inv,
        "businesses": biz,
        "penalties": penalties.list_for(conn, uid, 5),
        "block": penalties.active_block(conn, uid),
        "flags": conn.execute("SELECT COUNT(*) FROM flags WHERE user_id=? AND status='open'", (uid,)).fetchone()[0],
        "snapshots": conn.execute("SELECT COUNT(*) FROM snapshots WHERE user_id=?", (uid,)).fetchone()[0],
        "deposits": conn.execute("SELECT COUNT(*), COALESCE(SUM(principal),0) FROM deposits WHERE user_id=? AND status='open'", (uid,)).fetchone()[:],
        "loan": conn.execute("SELECT * FROM loans WHERE user_id=? AND status IN ('active','overdue')", (uid,)).fetchone(),
    }


def player_history(conn, admin_id, uid, flt="all", period="a", page=0):
    perms.require(conn, admin_id, "history.view")
    require_user(conn, uid)
    return history.query(conn, uid, flt, period, page)


# ---------- деньги ----------
def money_edit(conn, admin_id, target, amount, reason="—"):
    role = perms.require(conn, admin_id, "money.edit")
    if amount == 0 or abs(amount) > ADMIN_MAX_AMOUNT:
        raise GameError("Сумма должна быть ненулевой и не больше 1 000 000 000 000.")
    user = require_user(conn, target)
    delta = max(amount, -user["balance"])
    op = new_op_id()
    if delta:
        adjust(conn, target, "balance", delta, f"admin_money:{admin_id}", actor=f"admin:{admin_id}", op_id=op)
    log(conn, admin_id, role, "money_edit", target, "balance", user["balance"], user["balance"] + delta, reason, op)
    return delta


def _set_balance(conn, admin_id, role, target, value, reason):
    user = require_user(conn, target)
    delta = value - user["balance"]
    op = new_op_id()
    if delta:
        adjust(conn, target, "balance", delta, f"admin_set_balance:{admin_id}", actor=f"admin:{admin_id}", op_id=op)
    log(conn, admin_id, role, "set_balance", target, "balance", user["balance"], value, reason, op)


# ---------- предметы ----------
def give_item(conn, admin_id, target, token, qty, reason="—"):
    role = perms.require(conn, admin_id, "item.edit")
    item = catalog.resolve(conn, token)
    if item is None:
        raise GameError("Предмет не найден. Поиск: /item название")
    if qty <= 0 or qty > ADMIN_MAX_AMOUNT:
        raise GameError("Количество должно быть положительным.")
    require_user(conn, target)
    op = new_op_id()
    after = inventory.add_item(conn, target, item["id"], qty, f"admin_give:{admin_id}", f"admin:{admin_id}", op)
    log(conn, admin_id, role, "give_item", target, item["id"], after - qty, after, reason, op)
    return item, after


def _take_item(conn, admin_id, role, target, item, qty, reason):
    require_user(conn, target)
    have = inventory.amount_of(conn, target, item["id"])
    qty = min(qty, have)
    if qty <= 0:
        raise GameError("У игрока нет этого предмета.")
    op = new_op_id()
    after = inventory.take_item(conn, target, item["id"], qty, f"admin_take:{admin_id}", f"admin:{admin_id}", op)
    log(conn, admin_id, role, "take_item", target, item["id"], after + qty, after, reason, op)
    return qty


def take_item(conn, admin_id, target, token, qty, reason="—"):
    role = perms.require(conn, admin_id, "item.edit")
    item = catalog.resolve(conn, token)
    if item is None:
        raise GameError("Предмет не найден.")
    if qty <= 0:
        raise GameError("Количество должно быть положительным.")
    return item, _take_item(conn, admin_id, role, target, item, qty, reason)


# ---------- VIP / уровень ----------
def set_vip(conn, admin_id, target, value: int, reason="—"):
    role = perms.require(conn, admin_id, "vip.edit")
    user = require_user(conn, target)
    value = max(0, min(6, int(value)))
    vip_svc._set(conn, target, value, "admin")
    log(conn, admin_id, role, "set_vip", target, "vip", user["vip"], value, reason)


def set_level(conn, admin_id, target, level: int, reason="—"):
    role = perms.require(conn, admin_id, "level.edit")
    if not 1 <= level <= 1000:
        raise GameError("Уровень: от 1 до 1000.")
    user = require_user(conn, target)
    conn.execute("UPDATE users SET level=?, xp=? WHERE user_id=?", (level, levels.xp_for_level(level), target))
    log(conn, admin_id, role, "set_level", target, "level", f"{user['level']} (xp {user['xp']})",
        f"{level} (xp {levels.xp_for_level(level)})", reason)


# ---------- наказания ----------
def punish(conn, admin_id, target, kind, seconds, reason):
    perm = {"warn": "penalty.warn", "ban": "penalty.ban", "freeze": "penalty.freeze"}.get(kind)
    if perm is None:
        raise GameError("Вид наказания: warn, ban, freeze.")
    role = perms.require(conn, admin_id, perm)
    perms.guard_target(conn, admin_id, target)
    if not reason or reason == "—":
        raise GameError("Укажи причину.")
    pid = penalties.add(conn, admin_id, target, kind, reason, seconds)
    log(conn, admin_id, role, f"penalty_{kind}", target, f"penalty:{pid}", None,
        "навсегда" if not seconds else f"{seconds} сек.", reason)
    return pid


def unpunish(conn, admin_id, target, reason="—"):
    role = perms.require(conn, admin_id, "penalty.ban")
    n = penalties.revoke(conn, admin_id, target)
    if not n:
        raise GameError("Активных блокировок нет.")
    log(conn, admin_id, role, "penalty_revoke", target, None, n, 0, reason)
    return n


# ---------- подозрительные операции ----------
def flags_open(conn, admin_id, limit=10):
    perms.require(conn, admin_id, "flags")
    return conn.execute("SELECT * FROM flags WHERE status='open' ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def flag_get(conn, admin_id, flag_id):
    perms.require(conn, admin_id, "flags")
    row = conn.execute("SELECT * FROM flags WHERE id=?", (flag_id,)).fetchone()
    if row is None:
        raise GameError("Случай не найден.")
    return row


def flag_resolve(conn, admin_id, flag_id, action):
    role = perms.require(conn, admin_id, "flags")
    flag = flag_get(conn, admin_id, flag_id)
    if flag["status"] != "open":
        raise GameError("Случай уже обработан.")
    status = {"ok": "reviewed", "dismiss": "dismissed", "freeze": "actioned"}.get(action)
    if status is None:
        raise GameError("Неизвестное решение.")
    if action == "freeze":
        punish(conn, admin_id, flag["user_id"], "freeze", None, f"Подозрительная операция #{flag_id}: {flag['detail']}")
    cur = conn.execute(
        "UPDATE flags SET status=?, resolved_by=?, resolved_at=?, resolution=? WHERE id=? AND status='open'",
        (status, admin_id, now(), action, flag_id),
    )
    if cur.rowcount != 1:
        raise GameError("Случай уже обработан.")
    log(conn, admin_id, role, f"flag_{action}", flag["user_id"], f"flag:{flag_id}", "open", status, flag["detail"])


# ---------- каталог ----------
def item_get(conn, admin_id, item_id):
    perms.require(conn, admin_id, "item.edit")
    return catalog.require(conn, item_id), catalog.holders(conn, item_id), catalog.total_in_world(conn, item_id)


def item_create(conn, admin_id, item_id, name, category, rarity, value, description=""):
    role = perms.require(conn, admin_id, "catalog.edit")
    catalog.validate_new(item_id, name, rarity, value)
    if catalog.get(conn, item_id):
        raise GameError("Предмет с таким ID уже есть.")
    conn.execute(
        "INSERT INTO items(id,name,category,rarity,description,value,source,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (item_id, name.strip(), category.strip() or "misc", rarity, description, value, "Админ", now()),
    )
    log(conn, admin_id, role, "item_create", None, item_id, None, name)


def item_edit(conn, admin_id, item_id, field, raw):
    role = perms.require(conn, admin_id, "catalog.edit")
    item = catalog.require(conn, item_id)
    if field not in catalog.EDITABLE:
        raise GameError("Поле: " + ", ".join(catalog.EDITABLE))
    value = catalog.EDITABLE[field](raw) if catalog.EDITABLE[field] is not int else int(raw)
    if field == "rarity" and value not in catalog.RARITIES:
        raise GameError("Редкость: " + ", ".join(catalog.RARITIES))
    if field in ("value",) and value < 0:
        raise GameError("Стоимость не может быть отрицательной.")
    if field in ("tradable", "sellable", "usable", "enabled") and value not in (0, 1):
        raise GameError("Для флагов: 0 или 1.")
    conn.execute(f"UPDATE items SET {field}=? WHERE id=?", (value, item_id))
    log(conn, admin_id, role, "item_edit", None, f"{item_id}.{field}", item[field], value)


# ---------- аукцион ----------
def auction_cancel(conn, admin_id, aid, reason="—", notes=None, t=None):
    role = perms.require(conn, admin_id, "auction.edit")
    a = auction.withdraw(conn, None, aid, reason, t=t, notes=notes, forced_by=admin_id)
    log(conn, admin_id, role, "auction_cancel", a["seller_id"], f"auction:{aid}", "active", "cancelled", reason)
    return a


def auctions_active(conn, admin_id, limit=10):
    perms.require(conn, admin_id, "auction.edit")
    return auction.active_page(conn, "all", "end", 0, limit)[0]


# ---------- автомобили ----------
def car_give(conn, admin_id, target, token, reason="—"):
    role = perms.require(conn, admin_id, "car.edit")
    m = cars.find_model(conn, token)
    if m is None:
        raise GameError("Модель не найдена. Список: /carmodels")
    car_id = cars.mint(conn, m["id"], target, f"Админ {admin_id}: {reason}")
    log(conn, admin_id, role, "car_give", target, f"car:{car_id}", None, m["id"], reason)
    return cars.get(conn, car_id)


def car_take(conn, admin_id, car_id, to_id=None, reason="—"):
    """Изъять автомобиль у владельца (в резерв администрации = владелец to_id или сам админ). Экземпляр не удаляется."""
    role = perms.require(conn, admin_id, "car.edit")
    car = cars.get(conn, car_id)
    if car is None:
        raise GameError("Автомобиль не найден.")
    if car["status"] != "owned":
        raise GameError("Автомобиль занят (объявление/аукцион). Сначала снимите лот.")
    dest = to_id or admin_id
    conn.execute("UPDATE cars SET owner_id=?, acquired_at=? WHERE id=?", (dest, now(), car_id))
    cars._log(conn, car_id, car["owner_id"], dest, "admin", 0, reason)
    log(conn, admin_id, role, "car_take", car["owner_id"], f"car:{car_id}", car["owner_id"], dest, reason)
    return cars.get(conn, car_id)


def car_model_create(conn, admin_id, model_id, name, cls, rarity, price, value, speed, limit):
    role = perms.require(conn, admin_id, "car.edit")
    cars.create_model(conn, model_id, name, cls, rarity, price, value, speed, limit)
    log(conn, admin_id, role, "car_model_create", None, model_id, None, f"{name} лимит={limit}")


def car_model_edit(conn, admin_id, model_id, field, raw):
    role = perms.require(conn, admin_id, "car.edit")
    m = cars.model(conn, model_id)
    if m is None:
        raise GameError("Модель не найдена.")
    ints = ("price", "market_value", "speed", "purchasable", "tradable", "enabled")
    if field == "limit_total":
        value = int(raw)
        if value < m["minted"]:
            raise GameError(f"Лимит не может быть меньше уже выпущенного ({m['minted']}).")
    elif field in ints:
        value = int(raw)
        if value < 0:
            raise GameError("Значение не может быть отрицательным.")
    elif field in ("name", "description", "class"):
        value = raw
    else:
        raise GameError("Поле: price, market_value, speed, purchasable, tradable, enabled, limit_total, name, description, class")
    conn.execute(f"UPDATE car_models SET {field}=? WHERE id=?", (value, model_id))
    log(conn, admin_id, role, "car_model_edit", None, f"{model_id}.{field}", m[field], value)


def car_info(conn, admin_id, car_id):
    perms.require(conn, admin_id, "car.edit")
    car = cars.get(conn, car_id)
    if car is None:
        raise GameError("Автомобиль не найден.")
    return car, cars.history(conn, car_id, 10)


# ---------- события и новости ----------
def event_create(conn, admin_id, title, metric, hours, description="", corp=False):
    role = perms.require(conn, admin_id, "event.edit")
    eid = events.create(conn, admin_id, title, metric, hours, description)
    if corp:
        events.make_corp(conn, eid)
    log(conn, admin_id, role, "event_create", None, f"event:{eid}", None, title)
    return eid


def event_reward(conn, admin_id, event_id, place_from, place_to, kind, ref, amount):
    role = perms.require(conn, admin_id, "event.edit")
    rid = events.add_reward(conn, event_id, place_from, place_to, kind, ref, amount)
    log(conn, admin_id, role, "event_reward", None, f"event:{event_id}", None, f"{place_from}-{place_to}: {kind} {ref or ''} ×{amount}")
    return rid


def event_start(conn, admin_id, event_id):
    role = perms.require(conn, admin_id, "event.edit")
    events.start(conn, admin_id, event_id)
    log(conn, admin_id, role, "event_start", None, f"event:{event_id}", "draft", "active")


def event_end(conn, admin_id, event_id, cancel=False, notes=None):
    role = perms.require(conn, admin_id, "event.edit")
    winners = events.finish(conn, event_id, notes=notes, cancel=cancel)
    log(conn, admin_id, role, "event_cancel" if cancel else "event_end", None, f"event:{event_id}", "active", "cancelled" if cancel else "finished")
    return winners


def news_publish(conn, admin_id, title, body):
    role = perms.require(conn, admin_id, "news.edit")
    nid = news.publish(conn, "admin", title[:80], body[:600], "news", None, None, admin_id)
    log(conn, admin_id, role, "news_publish", None, f"news:{nid}", None, title)
    return nid


def news_hide(conn, admin_id, news_id, visible=False):
    role = perms.require(conn, admin_id, "news.edit")
    if news.get(conn, news_id) is None:
        raise GameError("Новость не найдена.")
    news.set_visible(conn, news_id, visible)
    log(conn, admin_id, role, "news_show" if visible else "news_hide", None, f"news:{news_id}", None, None)


# ---------- активы ----------
def asset_give(conn, admin_id, target, token, reason="—"):
    role = perms.require(conn, admin_id, "asset.edit")
    t = assets.find_type(conn, token)
    if t is None:
        raise GameError("Тип актива не найден. Список: /assettypes")
    aid = assets.mint(conn, t["id"], target, f"Админ {admin_id}: {reason}")
    log(conn, admin_id, role, "asset_give", target, f"asset:{aid}", None, t["id"], reason)
    return assets.get(conn, aid)


def asset_take(conn, admin_id, asset_id, to_id=None, reason="—"):
    """Изъять актив у владельца (передать to_id или администратору). Экземпляр не удаляется."""
    role = perms.require(conn, admin_id, "asset.edit")
    a = assets.get(conn, asset_id)
    if a is None:
        raise GameError("Актив не найден.")
    if a["status"] != "owned":
        raise GameError("Актив занят (объявление/аукцион). Сначала снимите лот.")
    if conn.execute("SELECT 1 FROM production_jobs WHERE asset_id=? AND status IN ('running','done')", (asset_id,)).fetchone():
        raise GameError("На заводе идёт производство или лежит неполученная продукция.")
    dest = to_id or admin_id
    conn.execute("UPDATE assets SET owner_id=?, acquired_at=?, last_claim=? WHERE id=?", (dest, now(), now(), asset_id))
    assets._log(conn, asset_id, a["owner_id"], dest, "admin", 0, reason)
    log(conn, admin_id, role, "asset_take", a["owner_id"], f"asset:{asset_id}", a["owner_id"], dest, reason)
    return assets.get(conn, asset_id)


def asset_type_create(conn, admin_id, type_id, name, rarity, price, upkeep, income, limit):
    role = perms.require(conn, admin_id, "asset.edit")
    assets.create_income_type(conn, type_id, name, rarity, price, upkeep, income, limit)
    log(conn, admin_id, role, "asset_type_create", None, type_id, None, f"{name} лимит={limit}")


def asset_type_edit(conn, admin_id, type_id, field, raw):
    role = perms.require(conn, admin_id, "asset.edit")
    t = assets.atype(conn, type_id)
    if t is None:
        raise GameError("Тип актива не найден.")
    ints = ("price", "upkeep", "income_per_hour", "output_milli", "capacity_hours", "purchasable", "tradable", "enabled")
    if field == "limit_total":
        value = int(raw)
        if value < t["minted"]:
            raise GameError(f"Лимит не может быть меньше уже выпущенного ({t['minted']}).")
    elif field in ints:
        value = int(raw)
        if value < 0 or (field == "capacity_hours" and value == 0):
            raise GameError("Некорректное значение.")
    elif field in ("name", "description"):
        value = raw
    else:
        raise GameError("Поле: price, upkeep, income_per_hour, output_milli, capacity_hours, purchasable, tradable, enabled, limit_total, name, description")
    conn.execute(f"UPDATE asset_types SET {field}=? WHERE id=?", (value, type_id))
    log(conn, admin_id, role, "asset_type_edit", None, f"{type_id}.{field}", t[field], value)


def asset_info(conn, admin_id, asset_id):
    perms.require(conn, admin_id, "asset.edit")
    a = assets.get(conn, asset_id)
    if a is None:
        raise GameError("Актив не найден.")
    return a, assets.history(conn, asset_id, 10)


# ---------- рынок товаров ----------
def market_cancel(conn, admin_id, offer_id, reason="—", notes=None):
    role = perms.require(conn, admin_id, "market.edit")
    o = market.cancel(conn, None, offer_id, forced=True)
    log(conn, admin_id, role, "market_cancel", o["seller_id"], f"offer:{offer_id}", f"{o['qty_left']} шт.", "снято", reason)
    if notes is not None:
        notes.append((o["seller_id"], f"❌ Ваше предложение #{offer_id} ({o['item_name']}) снято администрацией. Причина: {reason}. Остаток возвращён."))
    return o


# ---------- репутация ----------
def rep_adjust(conn, admin_id, uid, delta, reason):
    role = perms.require(conn, admin_id, "rep.edit")
    if role == "moderator" and delta > 0:
        raise GameError("Модератор может только снижать репутацию за подтверждённые нарушения.")
    perms.guard_target(conn, admin_id, uid) if delta < 0 else None
    old = reputation.score(conn, uid)
    new = reputation.admin_adjust(conn, admin_id, uid, delta, reason)
    log(conn, admin_id, role, "rep_adjust", uid, "reputation", old, new, reason)
    return old, new


def rep_info(conn, admin_id, uid):
    perms.require(conn, admin_id, "rep.edit")
    require_user(conn, uid)
    return {"score": reputation.score(conn, uid), "history": reputation.history(conn, uid, 10), "reviews": reputation.reviews_of(conn, uid, 8),
            "stats": reputation.stats(conn, uid), "title": reputation.title(conn, uid)}


def rep_review_remove(conn, admin_id, review_id, reason):
    role = perms.require(conn, admin_id, "rep.edit")
    if not reason or reason == "—":
        raise GameError("Укажи причину.")
    target = reputation.admin_remove_review(conn, admin_id, review_id, reason)
    log(conn, admin_id, role, "review_remove", target, f"review:{review_id}", "active", "removed", reason)
    return target


def rep_queue(conn, admin_id):
    perms.require(conn, admin_id, "rep.edit")
    appeals = conn.execute("SELECT * FROM appeals WHERE status='open' ORDER BY id LIMIT 10").fetchall()
    reports = conn.execute("SELECT rr.*, r.stars, r.text, r.target_id, r.reviewer_id FROM review_reports rr JOIN reviews r ON r.id=rr.review_id WHERE rr.status='open' ORDER BY rr.id LIMIT 10").fetchall()
    return appeals, reports


def appeal_resolve(conn, admin_id, appeal_id, accept, delta=0, note="—"):
    role = perms.require(conn, admin_id, "rep.edit")
    if role == "moderator":
        raise GameError("Апелляции рассматривают администраторы.")
    a = conn.execute("SELECT * FROM appeals WHERE id=?", (appeal_id,)).fetchone()
    if a is None or a["status"] != "open":
        raise GameError("Апелляция не найдена или уже решена.")
    if conn.execute("UPDATE appeals SET status=?, resolved_by=?, note=?, resolved_at=? WHERE id=? AND status='open'", ("accepted" if accept else "rejected", admin_id, note[:300], now(), appeal_id)).rowcount != 1:
        raise GameError("Апелляция уже решена.")
    if accept and delta:
        reputation.admin_adjust(conn, admin_id, a["user_id"], delta, f"апелляция #{appeal_id}: {note}")
    log(conn, admin_id, role, "appeal_accept" if accept else "appeal_reject", a["user_id"], f"appeal:{appeal_id}", "open", "решена", note)
    return a


# ---------- города, поездки, контракты ----------
def contract_create(conn, admin_id, code, city, title, item_id, qty, reward, rarity):
    role = perms.require(conn, admin_id, "travel.edit")
    cid = contracts.create(conn, code, city, title, item_id, qty, reward, rarity)
    log(conn, admin_id, role, "contract_create", None, f"contract:{cid}", None, f"{city}: {qty}×{item_id} → {reward}")
    return cid


def contract_toggle(conn, admin_id, contract_id, active):
    role = perms.require(conn, admin_id, "travel.edit")
    contracts.set_active(conn, contract_id, active)
    log(conn, admin_id, role, "contract_on" if active else "contract_off", None, f"contract:{contract_id}", None, None)


def trip_force(conn, admin_id, trip_id, reason="—", notes=None):
    role = perms.require(conn, admin_id, "travel.edit")
    tr = conn.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
    if tr is None or tr["status"] != "driving":
        raise GameError("Активная поездка не найдена.")
    if conn.execute("UPDATE trips SET arrives_at=? WHERE id=? AND status='driving'", (now(), trip_id)).rowcount == 1:
        travel.settle_due(conn, now(), notes)
    log(conn, admin_id, role, "trip_force", tr["user_id"], f"trip:{trip_id}", "driving", "arrived", reason)


# ---------- корпорации ----------
def corp_info(conn, admin_id, corp_id):
    perms.require(conn, admin_id, "corp.edit")
    c = corps.get(conn, corp_id)
    if c is None:
        raise GameError("Корпорация не найдена.")
    return c, corps.members(conn, corp_id), corps.log_page(conn, corp_id, 8)


def corp_disband_admin(conn, admin_id, corp_id, reason):
    role = perms.require(conn, admin_id, "corp.edit")
    if not reason or reason == "—":
        raise GameError("Укажи причину.")
    paid = corps.disband(conn, admin_id, corp_id=corp_id, forced=True)
    log(conn, admin_id, role, "corp_disband", None, f"corp:{corp_id}", "active", "disbanded", reason)
    return paid


# ---------- кредиты ----------
def credit_edit(conn, admin_id, target, amount, reason="—"):
    role = perms.require(conn, admin_id, "credits.edit")
    if amount == 0 or abs(amount) > 1_000_000_000:
        raise GameError("Некорректное количество кредитов.")
    old = credits.balance(conn, target)
    delta = max(amount, -old)
    if delta:
        credits.adjust(conn, target, delta, f"admin:{admin_id}", f"admin:{admin_id}")
    log(conn, admin_id, role, "credit_edit", target, "credits", old, old + delta, reason)
    return delta


# ---------- сезоны ----------
def season_start(conn, admin_id, name, days):
    role = perms.require(conn, admin_id, "season.edit")
    sid = seasons.start(conn, name, days)
    log(conn, admin_id, role, "season_start", None, f"season:{sid}", None, f"{name} {days} дн.")
    return sid


def season_finish(conn, admin_id, notes=None):
    role = perms.require(conn, admin_id, "season.edit")
    s = seasons.current(conn)
    if s is None:
        raise GameError("Сезон не идёт.")
    n = seasons.finish(conn, s["id"], notes=notes)
    log(conn, admin_id, role, "season_end", None, f"season:{s['id']}", "active", "finished")
    return n


# ---------- роли ----------
def role_set(conn, admin_id, target, role):
    perms.set_role(conn, admin_id, target, role)
    log(conn, admin_id, "owner", "role_set", target, "role", None, role)


def role_del(conn, admin_id, target):
    perms.del_role(conn, admin_id, target)
    log(conn, admin_id, "owner", "role_del", target, "role", None, None)


# ---------- снимки и восстановление ----------
def _snapshot_data(conn, uid):
    u = require_user(conn, uid)
    fields = ("balance", "bank", "xp", "level", "city", "vip", "last_mine", "last_daily")
    return json.dumps({
        "user": {f: u[f] for f in fields},
        "inventory": [[r["item"], r["amount"]] for r in conn.execute("SELECT item,amount FROM inventory WHERE user_id=? AND amount>0", (uid,))],
        "businesses": [[r["id"], r["name"], r["level"], r["last_claim"], r["city"]] for r in conn.execute("SELECT * FROM businesses WHERE user_id=?", (uid,))],
    }, ensure_ascii=False)


def snapshot(conn, admin_id, uid, reason="ручной снимок"):
    role = perms.require(conn, admin_id, "snapshot")
    sid = conn.execute(
        "INSERT INTO snapshots(user_id,taken_by,reason,data,created_at) VALUES(?,?,?,?,?)",
        (uid, admin_id, reason, _snapshot_data(conn, uid), now()),
    ).lastrowid
    log(conn, admin_id, role, "snapshot", uid, f"snapshot:{sid}", None, None, reason)
    return sid


def snapshots_of(conn, admin_id, uid, limit=10):
    perms.require(conn, admin_id, "snapshot")
    return conn.execute("SELECT id,reason,taken_by,created_at FROM snapshots WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


def _restore(conn, admin_id, role, uid, snap_id, reason):
    row = conn.execute("SELECT * FROM snapshots WHERE id=? AND user_id=?", (snap_id, uid)).fetchone()
    if row is None:
        raise GameError("Снимок не найден у этого игрока.")
    snapshot(conn, admin_id, uid, f"авто перед восстановлением #{snap_id}")
    data = json.loads(row["data"])
    cur = require_user(conn, uid)
    u, op = data["user"], new_op_id()
    for field in ("balance", "bank"):
        delta = u[field] - cur[field]
        if delta:
            adjust(conn, uid, field, delta, f"admin_restore:{admin_id}", actor=f"admin:{admin_id}", op_id=op)
    conn.execute("UPDATE users SET xp=?, level=?, city=?, vip=?, last_mine=?, last_daily=? WHERE user_id=?",
                 (u["xp"], u["level"], u["city"], u["vip"], u["last_mine"], u["last_daily"], uid))
    want = {i: a for i, a in data["inventory"]}
    have = {r["item"]: r["amount"] for r in conn.execute("SELECT item,amount FROM inventory WHERE user_id=?", (uid,))}
    for item in set(want) | set(have):
        diff = want.get(item, 0) - have.get(item, 0)
        if diff > 0:
            inventory.add_item(conn, uid, item, diff, f"admin_restore:{admin_id}", f"admin:{admin_id}", op)
        elif diff < 0:
            inventory.take_item(conn, uid, item, -diff, f"admin_restore:{admin_id}", f"admin:{admin_id}", op)
    conn.execute("DELETE FROM businesses WHERE user_id=?", (uid,))
    for bid, name, level, last_claim, *city in data["businesses"]:
        conn.execute("INSERT INTO businesses(id,user_id,name,level,last_claim,city) VALUES(?,?,?,?,?,?)", (bid, uid, name, level, last_claim, city[0] if city else None))
    log(conn, admin_id, role, "restore", uid, f"snapshot:{snap_id}", None, None, reason, op)


def _reset(conn, admin_id, role, uid, reason):
    snapshot(conn, admin_id, uid, "авто перед сбросом прогресса")
    cur = require_user(conn, uid)
    op = new_op_id()
    for field, start in (("balance", 1000), ("bank", 0)):
        delta = start - cur[field]
        if delta:
            adjust(conn, uid, field, delta, f"admin_reset:{admin_id}", actor=f"admin:{admin_id}", op_id=op)
    conn.execute("UPDATE users SET xp=0, level=1, city='Москва', vip=0, last_mine=0, last_daily=NULL WHERE user_id=?", (uid,))
    for r in conn.execute("SELECT item,amount FROM inventory WHERE user_id=? AND amount>0", (uid,)).fetchall():
        inventory.take_item(conn, uid, r["item"], r["amount"], f"admin_reset:{admin_id}", f"admin:{admin_id}", op)
    conn.execute("DELETE FROM businesses WHERE user_id=?", (uid,))
    conn.execute("UPDATE deposits SET status='cancelled', closed_at=?, payout=0 WHERE user_id=? AND status='open'", (now(), uid))
    conn.execute("UPDATE loans SET status='cancelled', closed_at=? WHERE user_id=? AND status IN ('active','overdue')", (now(), uid))
    log(conn, admin_id, role, "reset_player", uid, "progress", None, None, reason, op)


# ---------- подтверждения опасных операций ----------
def request(conn, admin_id, action, params: dict, reason="—"):
    """Готовит опасную операцию: показывает, что изменится, и ждёт подтверждения (одноразовый токен)."""
    role = None
    target = params.get("target")
    if action == "set_balance":
        role = perms.require(conn, admin_id, "money.edit")
        u = require_user(conn, target)
        if not 0 <= params["value"] <= ADMIN_MAX_AMOUNT:
            raise GameError("Некорректный баланс.")
        preview = f"Установить баланс игрока {target}: {money(u['balance'])} → {money(params['value'])}"
    elif action == "take_item":
        role = perms.require(conn, admin_id, "item.edit")
        item = catalog.resolve(conn, params["item"])
        if item is None:
            raise GameError("Предмет не найден.")
        require_user(conn, target)
        params["item"] = item["id"]
        preview = f"Изъять {params['qty']} × {item['name']} у игрока {target} (есть {inventory.amount_of(conn, target, item['id'])})"
    elif action == "reset":
        role = perms.require(conn, admin_id, "reset")
        perms.guard_target(conn, admin_id, target)
        u = require_user(conn, target)
        preview = (f"СБРОС ПРОГРЕССА игрока {target}: баланс {money(u['balance'])}, банк {money(u['bank'])}, "
                   f"уровень {u['level']}, предметы и предприятия будут обнулены. Снимок для восстановления создаётся автоматически.")
    elif action == "restore":
        role = perms.require(conn, admin_id, "snapshot")
        perms.require(conn, admin_id, "reset")
        preview = f"Восстановить игрока {target} из снимка #{params['snap']} (текущее состояние сохранится отдельным снимком)."
    elif action == "setting":
        role = perms.require(conn, admin_id, "settings.edit")
        value = settings.validate(params["key"], params["value"])
        preview = f"Настройка {params['key']}: {settings.get(conn, params['key'])} → {value}"
    elif action == "auction_cancel":
        role = perms.require(conn, admin_id, "auction.edit")
        a = auction.get(conn, params["aid"])
        if a is None or a["status"] != "active":
            raise GameError("Лот не найден или уже завершён.")
        preview = f"Снять лот #{a['id']} ({a['item_name']} × {a['qty']}), вернуть предмет продавцу и ставку лидеру."
    elif action == "ban":
        role = perms.require(conn, admin_id, "penalty.ban")
        perms.guard_target(conn, admin_id, target)
        require_user(conn, target)
        preview = f"БЕССРОЧНЫЙ БАН игрока {target}. Причина: {reason}"
    else:
        raise GameError("Неизвестная операция.")
    params["reason"] = reason
    token = new_op_id()
    conn.execute("DELETE FROM pending_admin WHERE created_at<?", (now() - ADMIN_CONFIRM_TTL,))
    conn.execute("INSERT INTO pending_admin(token,admin_id,action,params,preview,created_at) VALUES(?,?,?,?,?,?)",
                 (token, admin_id, action, json.dumps({"a": action, **params}, ensure_ascii=False), preview, now()))
    log(conn, admin_id, role, f"request_{action}", target, None, None, None, f"ожидает подтверждения: {preview}")
    return token, preview


def confirm(conn, admin_id, token, notes=None):
    """Выполняет подготовленную операцию ровно один раз."""
    row = conn.execute("SELECT * FROM pending_admin WHERE token=? AND admin_id=?", (token, admin_id)).fetchone()
    if row is None or row["created_at"] < now() - ADMIN_CONFIRM_TTL:
        raise GameError("Подтверждение устарело или уже использовано.")
    if conn.execute("DELETE FROM pending_admin WHERE token=? AND admin_id=?", (token, admin_id)).rowcount != 1:
        raise GameError("Подтверждение уже использовано.")
    p = json.loads(row["params"])
    action, target, reason = p["a"], p.get("target"), p.get("reason", "—")
    if action == "set_balance":
        role = perms.require(conn, admin_id, "money.edit")
        _set_balance(conn, admin_id, role, target, p["value"], reason)
    elif action == "take_item":
        role = perms.require(conn, admin_id, "item.edit")
        item = catalog.require(conn, p["item"])
        _take_item(conn, admin_id, role, target, item, p["qty"], reason)
    elif action == "reset":
        role = perms.require(conn, admin_id, "reset")
        perms.guard_target(conn, admin_id, target)
        _reset(conn, admin_id, role, target, reason)
    elif action == "restore":
        role = perms.require(conn, admin_id, "reset")
        _restore(conn, admin_id, role, target, p["snap"], reason)
    elif action == "setting":
        role = perms.require(conn, admin_id, "settings.edit")
        old = settings.apply(conn, admin_id, p["key"], p["value"], reason)
        log(conn, admin_id, role, "setting", None, p["key"], old, p["value"], reason)
    elif action == "auction_cancel":
        auction_cancel(conn, admin_id, p["aid"], reason, notes)
    elif action == "ban":
        punish(conn, admin_id, target, "ban", None, reason)
    return row["preview"]


def cancel(conn, admin_id, token):
    conn.execute("DELETE FROM pending_admin WHERE token=? AND admin_id=?", (token, admin_id))


# ---------- статистика, целостность, ошибки ----------
def server_stats(conn, admin_id):
    perms.require(conn, admin_id, "stats")
    t = now()
    q = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
    return {
        "players": q("SELECT COUNT(*) FROM users"),
        "active_24h": q("SELECT COUNT(*) FROM users WHERE last_seen>=?", t - 86400),
        "active_7d": q("SELECT COUNT(*) FROM users WHERE last_seen>=?", t - 7 * 86400),
        "money": q("SELECT COALESCE(SUM(balance+bank),0) FROM users"),
        "in_deposits": q("SELECT COALESCE(SUM(principal),0) FROM deposits WHERE status='open'"),
        "debt": q("SELECT COALESCE(SUM(principal+interest+late_fee-repaid),0) FROM loans WHERE status IN ('active','overdue')"),
        "items": q("SELECT COALESCE(SUM(amount),0) FROM inventory"),
        "catalog": q("SELECT COUNT(*) FROM items"),
        "businesses": q("SELECT COUNT(*) FROM businesses"),
        "banned": q("SELECT COUNT(DISTINCT user_id) FROM penalties WHERE status='active' AND kind IN ('ban','freeze')"),
        "flags": q("SELECT COUNT(*) FROM flags WHERE status='open'"),
        "ledger": q("SELECT COUNT(*) FROM ledger"),
        "admin_actions": q("SELECT COUNT(*) FROM admin_log"),
    }


def integrity(conn, admin_id):
    perms.require(conn, admin_id, "integrity")
    return antifraud.integrity_check(conn)


def errors_recent(conn, admin_id, limit=8):
    perms.require(conn, admin_id, "errors")
    return conn.execute("SELECT * FROM error_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def record_error(conn, where_, message):
    conn.execute("INSERT INTO error_log(created_at,where_,message) VALUES(?,?,?)", (now(), where_, str(message)[:900]))
    conn.execute("DELETE FROM error_log WHERE id<(SELECT MAX(id)-500 FROM error_log)")


def settings_list(conn, admin_id):
    perms.require(conn, admin_id, "settings.edit")
    return [(k, settings.get(conn, k), *settings.DEFS[k][:2], settings.DEFS[k][3]) for k in settings.DEFS], settings.history(conn)
