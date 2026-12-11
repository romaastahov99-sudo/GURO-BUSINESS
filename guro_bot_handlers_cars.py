import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_bot_media as media
from guro_bot_common import alert, fail, notify, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, fmt_date, gshort, money, parse_amount
import guro_game_auction as auction
import guro_game_cars as cars
import guro_game_catalog as catalog
import guro_game_players as players
from guro_game_data import CAR_FEE_PCT, CAR_MAX_LISTINGS, PAGE_SIZE

router = Router()
RARITY_ICON = {"common": "⚪", "uncommon": "🟢", "rare": "🔵", "epic": "🟣", "legendary": "🟡", "mythic": "🌸", "secret": "🔴"}
STATUS = {"owned": "в коллекции", "listed": "на рынке", "auction": "на аукционе"}
FILTERS = ("common", "uncommon", "rare", "epic", "legendary")


def _img(model_id) -> str:
    key = f"car_{model_id}"
    return key if media.has(key) else "cars"


def _kb(rows, back=("⬅️ Автомобили", "car"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


def _rar(r) -> str:
    return f"{RARITY_ICON.get(r, '•')} {esc(catalog.RARITY_TITLES.get(r, r))}"


def _series(limit, serial=None, minted=None) -> str:
    if limit is None:
        return ""
    return f" · серия {serial}/{limit}" if serial else f" · выпущено {minted}/{limit}"


# ---------- главное меню ----------
@router.message(Command("cars"))
@router.callback_query(F.data == "car")
async def cars_home(event, db):
    uid = event.from_user.id
    st = await db.read(cars.stats, uid)
    text = (f"🚗 <b>Автомобили GURO</b>\nТвоя коллекция: <b>{st['count']}</b> шт. · стоимость <b>{gshort(st['value'])}</b>\n{SEP}\n"
            f"Салон — новые машины, рынок — покупка у игроков (комиссия {CAR_FEE_PCT}%), мега-аукцион — редкие экземпляры.\n"
            "Лимитированные GURO выдаются только за события и решения администрации.")
    kb = InlineKeyboardBuilder()
    for label, data in (("🏪 Автосалон", "carsal:all:price:0"), ("🚘 Моя коллекция", "carm:0"), ("🛒 Рынок автомобилей", "carmk:all:price:0"),
                        ("🔨 Мега-аукцион", "aucl:car:end:0"), ("🏆 Легендарные GURO", "carreg"), ("🧾 Мои объявления", "carls"),
                        ("ℹ️ Как продавать", "carhelp")):
        kb.button(text=label, callback_data=data)
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(2, 2, 2, 1, 1)
    await reply(event, text, kb.as_markup(), image="cars")


HELP = ("ℹ️ <b>Автомобили: команды</b>\n/carsell НОМЕР ЦЕНА — выставить на рынок (5k, 2.5m)\n"
        "/caraucnew НОМЕР СТАРТ ЧАСЫ [выкуп=N] [резерв=N] — мега-аукцион\n"
        "/sendcar НОМЕР — передать (ответом на сообщение игрока, либо /sendcar НОМЕР ID)\n"
        "/car НОМЕР — карточка и история автомобиля\n"
        f"Рынок: до {CAR_MAX_LISTINGS} объявлений, комиссия {CAR_FEE_PCT}%. Автомобиль на рынке или аукционе нельзя продать, передать или выставить повторно.")


@router.callback_query(F.data == "carhelp")
async def cb_help(c: CallbackQuery):
    await reply(c, HELP, _kb([]), image="cars")


# ---------- салон ----------
def _model_text(m) -> str:
    lines = [f"🚗 <b>{esc(m['name'])}</b> · {esc(m['class'])}", f"{_rar(m['rarity'])}{_series(m['limit_total'], minted=m['minted'])}",
             f"⚡ Скорость: {m['speed']} км/ч (игровая) · 📅 {m['release_year']}",
             f"💰 Салон: <b>{gshort(m['price']) if m['purchasable'] else 'не продаётся'}</b> · рыночная стоимость: {gshort(m['market_value'])}"]
    if m["description"]:
        lines.append(esc(m["description"]))
    return "\n".join(lines)


async def _salon(event, db, rarity, sort, page, query=None):
    rows, total = await db.read(cars.salon_page, rarity, sort, page, PAGE_SIZE, query)
    kb = InlineKeyboardBuilder()
    for m in rows:
        kb.button(text=f"{RARITY_ICON.get(m['rarity'], '')} {m['name']} · {gshort(m['price'])}", callback_data=f"carmod:{m['id']}")
    for r in FILTERS:
        kb.button(text=("•" if r == rarity else "") + RARITY_ICON[r], callback_data=f"carsal:{r}:{sort}:0")
    for key, label in (("price", "💰↑"), ("price_desc", "💰↓"), ("speed", "⚡")):
        kb.button(text=("•" if key == sort else "") + label, callback_data=f"carsal:{rarity}:{key}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"carsal:{rarity}:{sort}:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"carsal:{rarity}:{sort}:{page + 1}")
    kb.button(text="⬅️ Автомобили", callback_data="car")
    kb.adjust(*([1] * len(rows)), 5, 3, 2, 1)
    await reply(event, f"🏪 <b>Автосалон</b> · {total} моделей" + (f" · «{esc(query)}»" if query else "") + "\nФильтр по редкости: ⚪🟢🔵🟣🟡. Поиск: /carfind название", kb.as_markup(), image="cars")


@router.callback_query(F.data.startswith("carsal:"))
async def cb_salon(c: CallbackQuery, db):
    _, rarity, sort, page = c.data.split(":")
    await _salon(c, db, rarity, sort if sort in cars.SORTS else "price", int(page))


@router.message(Command("carfind"))
async def cmd_find(m: Message, db):
    q = " ".join((m.text or "").split()[1:])
    if not q:
        await m.answer("Формат: /carfind название")
        return
    await _salon(m, db, "all", "price", 0, q)


@router.callback_query(F.data.startswith("carmod:"))
async def cb_model(c: CallbackQuery, db):
    m = await db.read(cars.model, c.data.split(":", 1)[1])
    if m is None:
        await alert(c, "Модель не найдена")
        return
    rows = [(f"🛒 Купить за {gshort(m['price'])}", f"carbuy:{m['id']}")] if m["purchasable"] and m["enabled"] else []
    await reply(c, _model_text(m), _kb(rows, back=("⬅️ Салон", "carsal:all:price:0")), image=_img(m["id"]))


@router.callback_query(F.data.startswith("carbuy:"))
async def cb_buy_confirm(c: CallbackQuery, db):
    m = await db.read(cars.model, c.data.split(":", 1)[1])
    if m is None:
        await alert(c, "Модель не найдена")
        return
    await reply(c, f"🛒 <b>Подтверди покупку</b>\n{esc(m['name'])}\nЦена: {money(m['price'])}",
                confirm_kb(f"carbuyok:{m['id']}", f"carmod:{m['id']}", "✅ Купить"), image=_img(m["id"]))


@router.callback_query(F.data.startswith("carbuyok:"))
async def cb_buy(c: CallbackQuery, db):
    mid = c.data.split(":", 1)[1]
    try:
        car_id = await db.tx(cars.buy_new, c.from_user.id, mid)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Автомобиль куплен!")
    await _car_card(c, db, car_id, "🎉 Покупка завершена!\n\n")


# ---------- коллекция и карточка ----------
async def _car_card(event, db, car_id, prefix=""):
    car = await db.read(cars.get, car_id)
    if car is None:
        await fail(event, "Автомобиль не найден.")
        return
    hist = await db.read(cars.history, car_id, 5)
    uid = event.from_user.id
    lines = [f"🚗 <b>{esc(car['model_name'])}</b> #{car['id']}{_series(car['limit_total'], car['serial'])}",
             f"{_rar(car['rarity'])} · {esc(car['class'])} · ⚡ {car['speed']} км/ч",
             f"Владелец: {esc(clip(car['owner_name'] or car['owner_id'], 18))} · {STATUS.get(car['status'], car['status'])}",
             f"💰 Рыночная стоимость: {gshort(car['market_value'])} · получен {fmt_date(time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(car['acquired_at'])))}",
             f"Источник: {esc(car['source'] or '—')}", SEP, "<b>История владельцев</b>"]
    kinds = {"mint": "выпущен", "buy": "покупка", "sale": "продажа", "transfer": "передача", "auction": "аукцион", "admin": "админ"}
    for h in hist:
        lines.append(f"{time.strftime('%d.%m.%y', time.localtime(h['created_at']))} {kinds.get(h['kind'], h['kind'])}: "
                     f"{esc(clip(h['from_name'] or '—', 12))} → {esc(clip(h['to_name'] or '—', 12))}" + (f" · {gshort(h['price'])}" if h["price"] else ""))
    rows = []
    if car["owner_id"] == uid and car["status"] == "owned":
        for pct in (90, 100, 120, 150):
            rows.append((f"🛒 На рынок за {pct}% ({gshort(car['market_value'] * pct // 100)})", f"carsell:{car_id}:{pct}"))
        rows.append(("🔨 Как выставить на аукцион", "carhelp"))
    await reply(event, prefix + "\n".join(lines), _kb(rows, back=("⬅️ Коллекция", "carm:0")), image=_img(car["model_id"]))


@router.callback_query(F.data.startswith("carc:"))
async def cb_car(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if raw.isdigit():
        await _car_card(c, db, int(raw))


@router.message(Command("car"))
async def cmd_car(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /car НОМЕР")
        return
    await _car_card(m, db, int(p[0]))


@router.callback_query(F.data.startswith("carm:"))
async def cb_collection(c: CallbackQuery, db):
    page = int(c.data.split(":", 1)[1])
    rows, total = await db.read(cars.my_cars, c.from_user.id, page)
    kb = InlineKeyboardBuilder()
    for car in rows:
        kb.button(text=f"{RARITY_ICON.get(car['rarity'], '')} {car['model_name']} #{car['id']} · {STATUS.get(car['status'], '')}", callback_data=f"carc:{car['id']}")
    if page > 0:
        kb.button(text="◀️", callback_data=f"carm:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"carm:{page + 1}")
    kb.button(text="⬅️ Автомобили", callback_data="car")
    kb.adjust(*([1] * len(rows)), 2, 1)
    st = await db.read(cars.stats, c.from_user.id)
    await reply(c, f"🚘 <b>Моя коллекция</b>\nАвтомобилей: {total} · стоимость {gshort(st['value'])}" + ("" if rows else "\nПока пусто — загляни в автосалон."), kb.as_markup(), image="cars")


# ---------- продажа на рынке ----------
@router.callback_query(F.data.startswith("carsell:"))
async def cb_sell_confirm(c: CallbackQuery, db):
    _, car_id, pct = c.data.split(":")
    car = await db.read(cars.get, int(car_id))
    if car is None:
        await alert(c, "Автомобиль не найден")
        return
    price = car["market_value"] * int(pct) // 100
    await reply(c, f"🛒 <b>Выставить на рынок?</b>\n{esc(car['model_name'])} #{car['id']}\nЦена: {money(price)}\nКомиссия при продаже: {CAR_FEE_PCT}%. Пока объявление активно, автомобиль заблокирован.",
                confirm_kb(f"carsellok:{car_id}:{pct}", f"carc:{car_id}", "✅ Выставить"), image=_img(car["model_id"]))


async def _do_list(event, db, car_id, price):
    try:
        lid = await db.tx(cars.list_car, event.from_user.id, car_id, price)
    except GameError as e:
        await fail(event, str(e))
        return
    await _listing_card(event, db, lid, "✅ Объявление создано.\n\n")


@router.callback_query(F.data.startswith("carsellok:"))
async def cb_sell(c: CallbackQuery, db):
    _, car_id, pct = c.data.split(":")
    car = await db.read(cars.get, int(car_id))
    if car is None:
        await alert(c, "Автомобиль не найден")
        return
    await _do_list(c, db, int(car_id), car["market_value"] * int(pct) // 100)


@router.message(Command("carsell"))
async def cmd_sell(m: Message, db):
    p = (m.text or "").split()[1:]
    price = parse_amount(p[1]) if len(p) >= 2 else None
    if not p or not p[0].isdigit() or price is None:
        await m.answer("Формат: /carsell НОМЕР ЦЕНА (например /carsell 5 2.5m)")
        return
    await _do_list(m, db, int(p[0]), price)


# ---------- рынок ----------
async def _listing_card(event, db, listing_id, prefix=""):
    res = await db.read(lambda conn, i: conn.execute(
        "SELECT l.*, c.id AS car_id, c.serial, m.id AS model_id, m.name AS model_name, m.rarity, m.limit_total, m.speed, m.market_value, u.first_name AS seller_name "
        "FROM car_listings l JOIN cars c ON c.id=l.car_id JOIN car_models m ON m.id=c.model_id LEFT JOIN users u ON u.user_id=l.seller_id WHERE l.id=?", (i,)).fetchone(), listing_id)
    if res is None:
        await fail(event, "Объявление не найдено.")
        return
    uid = event.from_user.id
    lines = [f"🛒 <b>Объявление #{res['id']}</b>", f"🚗 {esc(res['model_name'])} #{res['car_id']}{_series(res['limit_total'], res['serial'])}",
             f"{_rar(res['rarity'])} · ⚡ {res['speed']} км/ч", f"Продавец: {esc(clip(res['seller_name'] or res['seller_id'], 18))}",
             f"💰 Цена: <b>{gshort(res['price'])}</b> (рыночная {gshort(res['market_value'])})", f"Статус: {esc(res['status'])}"]
    rows = []
    if res["status"] == "active":
        rows.append(("❌ Снять с продажи", f"carlc:{res['id']}") if res["seller_id"] == uid else (f"🛒 Купить за {gshort(res['price'])}", f"carlbuy:{res['id']}"))
    rows.append(("📜 История машины", f"carc:{res['car_id']}"))
    await reply(event, prefix + "\n".join(lines), _kb(rows, back=("⬅️ Рынок", "carmk:all:price:0")), image=_img(res["model_id"]))


@router.callback_query(F.data.startswith("carmk:"))
async def cb_market(c: CallbackQuery, db):
    _, rarity, sort, page = c.data.split(":")
    page = int(page)
    rows, total = await db.read(cars.listings_page, rarity, sort, page)
    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(text=f"{RARITY_ICON.get(r['rarity'], '')} {r['model_name']} #{r['car_id']} · {gshort(r['price'])}", callback_data=f"carl:{r['listing_id']}")
    for r in FILTERS:
        kb.button(text=("•" if r == rarity else "") + RARITY_ICON[r], callback_data=f"carmk:{r}:{sort}:0")
    for key, label in (("price", "💰↑"), ("price_desc", "💰↓"), ("new", "🆕")):
        kb.button(text=("•" if key == sort else "") + label, callback_data=f"carmk:{rarity}:{key}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"carmk:{rarity}:{sort}:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"carmk:{rarity}:{sort}:{page + 1}")
    kb.button(text="⬅️ Автомобили", callback_data="car")
    kb.adjust(*([1] * len(rows)), 5, 3, 2, 1)
    await reply(c, f"🛒 <b>Рынок автомобилей</b> · {total} объявлений", kb.as_markup(), image="cars")


@router.callback_query(F.data.startswith("carl:"))
async def cb_listing(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if raw.isdigit():
        await _listing_card(c, db, int(raw))


@router.callback_query(F.data.startswith("carlbuy:"))
async def cb_lbuy_confirm(c: CallbackQuery):
    lid = c.data.split(":", 1)[1]
    await reply(c, f"🛒 <b>Подтверди покупку</b> объявления #{esc(lid)}. Деньги спишутся сразу, автомобиль перейдёт к тебе.",
                confirm_kb(f"carlbuyok:{lid}", f"carl:{lid}", "✅ Купить"), image="cars")


@router.callback_query(F.data.startswith("carlbuyok:"))
async def cb_lbuy(c: CallbackQuery, db):
    lid = int(c.data.split(":", 1)[1])
    try:
        car, row = await db.tx(cars.buy_listing, c.from_user.id, lid)
    except GameError as e:
        await alert(c, str(e))
        return
    await notify(c.bot, [(row["seller_id"], f"✅ Ваш автомобиль «{car['model_name']}» #{car['id']} продан за {money(row['price'])} (комиссия {CAR_FEE_PCT}%).")])
    await c.answer("Автомобиль куплен!")
    await _car_card(c, db, car["id"], "🎉 Покупка завершена!\n\n")


@router.callback_query(F.data.startswith("carlc:"))
async def cb_lcancel(c: CallbackQuery, db):
    lid = int(c.data.split(":", 1)[1])
    try:
        await db.tx(cars.cancel_listing, c.from_user.id, lid)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Объявление снято")
    await _listing_card(c, db, lid)


@router.callback_query(F.data == "carls")
async def cb_my_listings(c: CallbackQuery, db):
    rows = await db.read(cars.my_listings, c.from_user.id)
    await reply(c, "🧾 <b>Мои объявления</b>\n" + ("Нет активных." if not rows else "Нажми, чтобы открыть."),
                _kb([(f"#{r['id']} {r['model_name']} #{r['car_id']} · {gshort(r['price'])}", f"carl:{r['id']}") for r in rows]), image="cars")


# ---------- реестр ----------
@router.callback_query(F.data == "carreg")
async def cb_registry(c: CallbackQuery, db):
    data = await db.read(cars.registry)
    lines = ["🏆 <b>Легендарные автомобили GURO</b>", "Лимитированные серии: экземпляров не станет больше никогда."]
    for m, owners in data:
        lines.append(f"{SEP}\n{RARITY_ICON.get(m['rarity'], '')} <b>{esc(m['name'])}</b> — выпущено {m['minted']}/{m['limit_total']} · {gshort(m['market_value'])}")
        for o in owners:
            lines.append(f"  #{o['serial']}: {esc(clip(o['first_name'] or o['owner_id'], 16))} · {STATUS.get(o['status'], o['status'])} (авто #{o['id']})")
        if not owners:
            lines.append("  ещё не выдано")
    await reply(c, "\n".join(lines)[:3900], _kb([]), image="cars")


# ---------- аукцион и передача ----------
@router.message(Command("caraucnew"))
async def cmd_car_auction(m: Message, db):
    parts = (m.text or "").split()[1:]
    opts, words = {}, []
    for p in parts:
        key, sep, val = p.partition("=")
        if sep and key.lower() in ("выкуп", "резерв", "buyout", "reserve"):
            opts["buyout" if key.lower() in ("выкуп", "buyout") else "reserve"] = parse_amount(val)
        else:
            words.append(p)
    if len(words) < 3 or not words[0].isdigit() or parse_amount(words[1]) is None or not words[2].isdigit() or any(v is None for v in opts.values()):
        await m.answer("Формат: /caraucnew НОМЕР СТАРТ ЧАСЫ [выкуп=N] [резерв=N] [текст]\nПример: /caraucnew 5 10m 72 выкуп=300m резерв=60m")
        return
    try:
        aid = await db.tx(auction.create_car, m.from_user.id, int(words[0]), parse_amount(words[1]), int(words[2]),
                          opts.get("buyout"), opts.get("reserve"), " ".join(words[3:]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"✅ Лот #{aid} выставлен на мега-аукцион. Открыть: /lot {aid}")


@router.message(Command("sendcar"))
async def cmd_sendcar(m: Message, db):
    p = (m.text or "").split()[1:]
    reply_msg = getattr(m, "reply_to_message", None)
    target = reply_msg.from_user.id if reply_msg is not None and getattr(reply_msg, "from_user", None) else (int(p[1]) if len(p) >= 2 and p[1].isdigit() else None)
    if not p or not p[0].isdigit() or target is None:
        await m.answer("Формат: /sendcar НОМЕР — ответом на сообщение игрока, или /sendcar НОМЕР ID")
        return
    try:
        car = await db.tx(cars.transfer, m.from_user.id, target, int(p[0]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"🚗 Автомобиль «{esc(car['model_name'])}» #{car['id']} передан игроку {esc(clip(car['owner_name'] or target, 16))}.")
    await notify(m.bot, [(target, f"🚗 Вам передали автомобиль «{car['model_name']}» #{car['id']}.")])
