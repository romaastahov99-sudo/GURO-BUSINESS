import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_bot_media as media
from guro_bot_common import alert, fail, notify, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, fmt_date, fmt_wait, gshort, money, parse_amount
import guro_game_assets as assets
import guro_game_auction as auction
import guro_game_catalog as catalog
import guro_game_inventory as inventory
from guro_game_data import ASSET_FEE_PCT, ASSET_MAX_LEVEL, ASSET_MAX_LISTINGS, PAGE_SIZE, RECIPES

router = Router()
ICON = {"common": "⚪", "uncommon": "🟢", "rare": "🔵", "epic": "🟣", "legendary": "🟡", "mythic": "🌸", "secret": "🔴"}
CAT = {"extractor": "⛏ Добыча", "factory": "🏭 Завод", "income": "💼 Доход", "estate": "🏠 Недвижимость", "grid": "🔌 Энергосеть"}
STATUS = {"owned": "в работе", "listed": "на рынке", "auction": "на аукционе"}


def _img(type_id) -> str:
    key = f"asset_{type_id}"
    return key if media.has(key) else "assets"


def _kb(rows, back=("⬅️ Активы", "ast"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


def _series(limit, serial=None, minted=None) -> str:
    if limit is None:
        return ""
    return f" · №{serial}/{limit}" if serial else f" · выпущено {minted}/{limit}"


@router.message(Command("assets"))
@router.callback_query(F.data == "ast")
async def assets_home(event, db):
    uid = event.from_user.id
    rows, total = await db.read(assets.my_assets, uid, 0, 1)
    value = await db.read(assets.portfolio_value, uid)
    text = (f"🏭 <b>Активы GURO</b>\nУ тебя: <b>{total}</b> шт. · стоимость первой продажи {gshort(value)}\n{SEP}\n"
            "⛏ добывающие предприятия копят ресурсы, 🏭 заводы перерабатывают их в товары, 💼 порты и аэропорты приносят доход.\n"
            f"Ограниченные серии продаются первыми покупателями, дальше — рынок (комиссия {ASSET_FEE_PCT}%) и аукцион.")
    kb = InlineKeyboardBuilder()
    for label, data in (("🛒 Магазин активов", "astsh:all:0"), ("🧰 Мои активы", "astm:0"), ("🏪 Рынок активов", "astmk:all:0"),
                        ("🔨 Мега-аукцион", "aucl:asset:end:0"), ("📖 Реестр GURO", "astreg"), ("🧾 Мои объявления", "astls"),
                        ("📦 Продать товары", "sellgoods"), ("ℹ️ Как это работает", "asthelp")):
        kb.button(text=label, callback_data=data)
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(2, 2, 2, 2, 1)
    await reply(event, text, kb.as_markup(), image="assets")


HELP = ("ℹ️ <b>Активы: как это работает</b>\n⛏ Добыча и 💼 доход копятся до 24 часов — забирай кнопкой «Собрать». Содержание платишь при сборе.\n"
        "🏭 Заводы: выбери рецепт и число запусков, ресурсы списываются сразу, готовое забираешь позже. Уровень завода = число линий и скорость.\n"
        "⬆️ Улучшение даёт +25% выработки за уровень (до 10-го), содержание растёт на 15%.\n"
        "Команды: /astsell НОМЕР ЦЕНА · /astaucnew НОМЕР СТАРТ ЧАСЫ [выкуп=] [резерв=] · /sendasset НОМЕР · /asset НОМЕР · /sellgoods\n"
        f"Продавать, передавать и выставлять можно только свободные активы без накопленного и без идущего производства. Рынок: до {ASSET_MAX_LISTINGS} объявлений.")


@router.callback_query(F.data == "asthelp")
async def cb_help(c: CallbackQuery):
    await reply(c, HELP, _kb([]), image="assets")


# ---------- магазин ----------
def _type_text(t) -> str:
    left = "" if t["limit_total"] is None else f" · осталось {t['limit_total'] - t['minted']}"
    lines = [f"{CAT.get(t['category'], t['category'])} <b>{esc(t['name'])}</b>", f"{ICON.get(t['rarity'], '')} {esc(catalog.RARITY_TITLES.get(t['rarity'], t['rarity']))}{_series(t['limit_total'], minted=t['minted'])}{left}"]
    if t["category"] == "extractor":
        lines.append(f"Добыча: {t['output_milli'] / 1000:g} × {esc(t['output_item'])} в час (ур.1) · копится до {t['capacity_hours']} ч")
    elif t["category"] == "grid":
        lines.append("Доход: комиссия с продаж энергии через сеть. Управление: /grid")
    elif t["category"] in ("income", "estate"):
        lines.append(f"Доход: {gshort(t['income_per_hour'])} в час (ур.1) · копится до {t['capacity_hours']} ч")
    else:
        lines.append("Рецепты: " + ", ".join(RECIPES[r][4] for r in assets.recipes_for(t["id"])))
    lines.append(f"Содержание: {gshort(t['upkeep'])} {'за запуск' if t['category'] == 'factory' else 'в час'}")
    lines.append(f"💰 Цена: <b>{gshort(t['price']) if t['purchasable'] else 'не продаётся'}</b>")
    if t["description"]:
        lines.append(esc(t["description"]))
    return "\n".join(lines)


@router.callback_query(F.data.startswith("astsh:"))
async def cb_shop(c: CallbackQuery, db):
    _, cat, page = c.data.split(":")
    page = int(page)
    rows, total = await db.read(assets.shop_page, cat, page)
    kb = InlineKeyboardBuilder()
    for t in rows:
        kb.button(text=f"{ICON.get(t['rarity'], '')} {t['name']} · {gshort(t['price'])}", callback_data=f"astt:{t['id']}")
    for key, label in (("all", "Все"), ("extractor", "⛏"), ("factory", "🏭"), ("income", "💼"), ("estate", "🏠")):
        kb.button(text=("•" if key == cat else "") + label, callback_data=f"astsh:{key}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"astsh:{cat}:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"astsh:{cat}:{page + 1}")
    kb.button(text="⬅️ Активы", callback_data="ast")
    kb.adjust(*([1] * len(rows)), 5, 2, 1)
    await reply(c, f"🛒 <b>Магазин активов</b> · {total} в продаже\nРаспроданные серии ищи на рынке и аукционе.", kb.as_markup(), image="assets")


@router.callback_query(F.data.startswith("astt:"))
async def cb_type(c: CallbackQuery, db):
    t = await db.read(assets.atype, c.data.split(":", 1)[1])
    if t is None:
        await alert(c, "Не найдено")
        return
    soldout = t["limit_total"] is not None and t["minted"] >= t["limit_total"]
    rows = [(f"🛒 Купить за {gshort(t['price'])}", f"astbuy:{t['id']}")] if t["purchasable"] and t["enabled"] and not soldout else []
    await reply(c, _type_text(t) + ("\n🚫 Все экземпляры проданы" if soldout else ""), _kb(rows, back=("⬅️ Магазин", "astsh:all:0")), image=_img(t["id"]))


@router.callback_query(F.data.startswith("astbuy:"))
async def cb_buy_confirm(c: CallbackQuery, db):
    t = await db.read(assets.atype, c.data.split(":", 1)[1])
    if t is None:
        await alert(c, "Не найдено")
        return
    await reply(c, f"🛒 <b>Подтверди покупку</b>\n{esc(t['name'])}\nЦена: {money(t['price'])}",
                confirm_kb(f"astbuyok:{t['id']}", f"astt:{t['id']}", "✅ Купить"), image=_img(t["id"]))


@router.callback_query(F.data.startswith("astbuyok:"))
async def cb_buy(c: CallbackQuery, db):
    try:
        aid = await db.tx(assets.buy_new, c.from_user.id, c.data.split(":", 1)[1])
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Актив куплен!")
    await _card(c, db, aid, "🎉 Покупка завершена!\n\n")


# ---------- карточка и управление ----------
async def _card(event, db, asset_id, prefix=""):
    a = await db.read(assets.get, asset_id)
    if a is None:
        await fail(event, "Актив не найден.")
        return
    t0 = int(time.time())
    hist = await db.read(assets.history, asset_id, 4)
    jobs = await db.read(assets.jobs_of, asset_id)
    lines = [f"{CAT.get(a['category'], '')} <b>{esc(a['type_name'])}</b> #{a['id']}{_series(a['limit_total'], a['serial'])} · ур. {a['level']}/{ASSET_MAX_LEVEL}",
             f"{ICON.get(a['rarity'], '')} {esc(catalog.RARITY_TITLES.get(a['rarity'], a['rarity']))} · {STATUS.get(a['status'], a['status'])}",
             f"Владелец: {esc(clip(a['owner_name'] or a['owner_id'], 18))} · с {fmt_date(time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(a['acquired_at'])))}", SEP]
    uid = event.from_user.id
    mine = a["owner_id"] == uid and a["status"] == "owned"
    rows = []
    if a["category"] == "factory":
        slots = a["level"]
        lines.append(f"Линии: {len(jobs)}/{slots} · стоимость запуска {gshort(assets.upkeep_eff(a['upkeep'], a['level']))}")
        for j in jobs:
            left = j["finish_at"] - t0
            lines.append(f"• {esc(RECIPES[j['recipe']][4])} ×{j['runs']} — " + ("готово ✅" if left <= 0 else f"ещё {fmt_wait(left)}"))
        if mine:
            for rid in assets.recipes_for(a["type_id"]):
                rec = RECIPES[rid]
                ins = " + ".join(f"{q}×{n}" for n, q in rec[1].items())
                rows.append((f"▶️ {rec[4]}: {ins}", f"astrc:{asset_id}:{rid}"))
            if any(j["finish_at"] <= t0 and j["status"] == "running" for j in jobs):
                rows.append(("📥 Забрать готовое", f"astjc:{asset_id}"))
    elif a["category"] == "grid":
        lines.append("Энергосеть: доход — комиссия с продаж электричества в городе.")
        rows.append(("🔌 Управление сетью", "grid"))
    else:
        p = await db.read(lambda conn, x: assets.pending(conn, assets.get(conn, x)), asset_id)
        if a["category"] == "extractor":
            lines.append(f"Выработка: {a['output_milli'] * assets.level_mult(a['level']) / 100 / 1000:g} × {esc(a['output_item'])}/ч")
            lines.append(f"Накоплено: <b>{p['units']}</b> × {esc(a['output_item'])}" + (" (склад полон)" if p["full"] else ""))
        else:
            lines.append(f"Доход: {gshort(a['income_per_hour'] * assets.level_mult(a['level']) // 100)}/ч · накоплено <b>{gshort(p['money'])}</b>" + (" (склад полон)" if p["full"] else ""))
        lines.append(f"Содержание за накопленное: {gshort(p['upkeep'])}")
        if mine:
            rows.append(("📥 Собрать", f"astc:{asset_id}"))
    if a["level"] < ASSET_MAX_LEVEL:
        lines.append(f"⬆️ Улучшение до {a['level'] + 1}: {gshort(assets.upgrade_cost(a['price'], a['level']))}")
        if mine:
            rows.append(("⬆️ Улучшить", f"astu:{asset_id}"))
    if mine:
        for pct in (90, 100, 120, 150):
            rows.append((f"🛒 На рынок за {pct}% ({gshort(a['price'] * pct // 100)})", f"astsell:{asset_id}:{pct}"))
    lines.append(SEP)
    kinds = {"mint": "выпущен", "sale": "продажа", "transfer": "передача", "auction": "аукцион", "admin": "админ", "upgrade": "улучшение"}
    for h in hist:
        lines.append(f"{time.strftime('%d.%m.%y', time.localtime(h['created_at']))} {kinds.get(h['kind'], h['kind'])}: {esc(clip(h['from_name'] or '—', 10))} → {esc(clip(h['to_name'] or '—', 10))}" + (f" · {gshort(h['price'])}" if h["price"] else ""))
    await reply(event, prefix + "\n".join(lines), _kb(rows, back=("⬅️ Мои активы", "astm:0")), image=_img(a["type_id"]))


@router.callback_query(F.data.startswith("asta:"))
async def cb_asset(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if raw.isdigit():
        await _card(c, db, int(raw))


@router.message(Command("asset"))
async def cmd_asset(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /asset НОМЕР")
        return
    await _card(m, db, int(p[0]))


@router.callback_query(F.data.startswith("astm:"))
async def cb_my(c: CallbackQuery, db):
    page = int(c.data.split(":", 1)[1])
    rows, total = await db.read(assets.my_assets, c.from_user.id, page)
    kb = InlineKeyboardBuilder()
    for a in rows:
        kb.button(text=f"{ICON.get(a['rarity'], '')} {a['type_name']} #{a['id']} · ур.{a['level']} · {STATUS.get(a['status'], '')}", callback_data=f"asta:{a['id']}")
    if page > 0:
        kb.button(text="◀️", callback_data=f"astm:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"astm:{page + 1}")
    kb.button(text="⬅️ Активы", callback_data="ast")
    kb.adjust(*([1] * len(rows)), 2, 1)
    await reply(c, f"🧰 <b>Мои активы</b> · {total}" + ("" if rows else "\nПока пусто — загляни в магазин."), kb.as_markup(), image="assets")


@router.callback_query(F.data.startswith("astc:"))
async def cb_collect(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    try:
        p = await db.tx(assets.collect, c.from_user.id, aid)
    except GameError as e:
        await alert(c, str(e))
        return
    got = f"{p['units']} шт." if p["units"] else gshort(p["money"])
    await c.answer(f"Собрано: {got} (содержание {gshort(p['upkeep'])})")
    await _card(c, db, aid)


@router.callback_query(F.data.startswith("astu:"))
async def cb_upgrade_confirm(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    a = await db.read(assets.get, aid)
    if a is None:
        await alert(c, "Не найдено")
        return
    await reply(c, f"⬆️ <b>Улучшить {esc(a['type_name'])} #{aid}?</b>\nУровень {a['level']} → {a['level'] + 1}\nЦена: {money(assets.upgrade_cost(a['price'], a['level']))}",
                confirm_kb(f"astuok:{aid}", f"asta:{aid}", "✅ Улучшить"), image=_img(a["type_id"]))


@router.callback_query(F.data.startswith("astuok:"))
async def cb_upgrade(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    try:
        lvl = await db.tx(assets.upgrade, c.from_user.id, aid)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Уровень {lvl}!")
    await _card(c, db, aid)


# ---------- производство ----------
@router.callback_query(F.data.startswith("astrc:"))
async def cb_recipe(c: CallbackQuery, db):
    _, aid, rid = c.data.split(":")
    rec = RECIPES.get(rid)
    if rec is None:
        await alert(c, "Рецепт не найден")
        return
    ins = ", ".join(f"{q} × {n}" for n, q in rec[1].items())
    outs = ", ".join(f"{q} × {n}" for n, q in rec[2].items())
    rows = [(f"▶️ {n} запуск(ов)", f"astj:{aid}:{rid}:{n}") for n in (1, 5, 10, 25)]
    await reply(c, f"🏭 <b>{esc(rec[4])}</b>\nНа 1 запуск: {esc(ins)} → {esc(outs)}\nВремя 1 запуска: {rec[3]} мин. (на 1 уровне).", _kb(rows, back=("⬅️ Завод", f"asta:{aid}"), width=2), image="assets")


@router.callback_query(F.data.startswith("astj:"))
async def cb_start_job(c: CallbackQuery, db):
    _, aid, rid, runs = c.data.split(":")
    try:
        await db.tx(assets.start_job, c.from_user.id, int(aid), rid, int(runs))
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Производство запущено")
    await _card(c, db, int(aid))


@router.callback_query(F.data.startswith("astjc:"))
async def cb_collect_jobs(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    try:
        out = await db.tx(assets.collect_jobs, c.from_user.id, aid)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Получено: " + ", ".join(f"{q}×{n}" for n, q in out)[:150])
    await _card(c, db, aid)


@router.message(Command("sellgoods"))
@router.callback_query(F.data == "sellgoods")
async def sell_goods(event, db):
    try:
        total, sold = await db.tx(inventory.sell_goods, event.from_user.id)
    except GameError as e:
        await fail(event, str(e))
        return
    await reply(event, "📦 <b>Товары проданы</b>\n" + "\n".join(f"• {esc(n)} ×{q} — {money(s)}" for n, q, s in sold) + f"\n\nПолучено: <b>{money(total)}</b>", _kb([]), image="assets")


# ---------- рынок ----------
@router.callback_query(F.data.startswith("astsell:"))
async def cb_sell_confirm(c: CallbackQuery, db):
    _, aid, pct = c.data.split(":")
    a = await db.read(assets.get, int(aid))
    if a is None:
        await alert(c, "Не найдено")
        return
    price = a["price"] * int(pct) // 100
    await reply(c, f"🛒 <b>Выставить на рынок?</b>\n{esc(a['type_name'])} #{aid}\nЦена: {money(price)}\nКомиссия при продаже: {ASSET_FEE_PCT}%.",
                confirm_kb(f"astsellok:{aid}:{pct}", f"asta:{aid}", "✅ Выставить"), image=_img(a["type_id"]))


async def _do_list(event, db, aid, price):
    try:
        lid = await db.tx(assets.list_asset, event.from_user.id, aid, price)
    except GameError as e:
        await fail(event, str(e))
        return
    await _listing(event, db, lid, "✅ Объявление создано.\n\n")


@router.callback_query(F.data.startswith("astsellok:"))
async def cb_sell(c: CallbackQuery, db):
    _, aid, pct = c.data.split(":")
    a = await db.read(assets.get, int(aid))
    if a is None:
        await alert(c, "Не найдено")
        return
    await _do_list(c, db, int(aid), a["price"] * int(pct) // 100)


@router.message(Command("astsell"))
async def cmd_sell(m: Message, db):
    p = (m.text or "").split()[1:]
    price = parse_amount(p[1]) if len(p) >= 2 else None
    if not p or not p[0].isdigit() or price is None:
        await m.answer("Формат: /astsell НОМЕР ЦЕНА (например /astsell 3 5m)")
        return
    await _do_list(m, db, int(p[0]), price)


async def _listing(event, db, lid, prefix=""):
    r = await db.read(lambda conn, i: conn.execute(
        "SELECT l.*, a.id AS aid, a.serial, a.level, t.id AS tid, t.name, t.rarity, t.limit_total, u.first_name AS seller_name FROM asset_listings l "
        "JOIN assets a ON a.id=l.asset_id JOIN asset_types t ON t.id=a.type_id LEFT JOIN users u ON u.user_id=l.seller_id WHERE l.id=?", (i,)).fetchone(), lid)
    if r is None:
        await fail(event, "Объявление не найдено.")
        return
    uid = event.from_user.id
    rows = []
    if r["status"] == "active":
        rows.append(("❌ Снять с продажи", f"astlc:{lid}") if r["seller_id"] == uid else (f"🛒 Купить за {gshort(r['price'])}", f"astlbuy:{lid}"))
    rows.append(("📋 Карточка актива", f"asta:{r['aid']}"))
    text = (f"🏪 <b>Объявление #{lid}</b>\n🏭 {esc(r['name'])} #{r['aid']}{_series(r['limit_total'], r['serial'])} · ур. {r['level']}\n"
            f"Продавец: {esc(clip(r['seller_name'] or r['seller_id'], 18))}\n💰 Цена: <b>{gshort(r['price'])}</b> · статус: {esc(r['status'])}")
    await reply(event, prefix + text, _kb(rows, back=("⬅️ Рынок", "astmk:all:0")), image=_img(r["tid"]))


@router.callback_query(F.data.startswith("astmk:"))
async def cb_market(c: CallbackQuery, db):
    _, cat, page = c.data.split(":")
    page = int(page)
    rows, total = await db.read(assets.listings_page, cat, page)
    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(text=f"{ICON.get(r['rarity'], '')} {r['type_name']} #{r['asset_id']} · ур.{r['level']} · {gshort(r['price'])}", callback_data=f"astl:{r['listing_id']}")
    for key, label in (("all", "Все"), ("extractor", "⛏"), ("factory", "🏭"), ("income", "💼"), ("estate", "🏠")):
        kb.button(text=("•" if key == cat else "") + label, callback_data=f"astmk:{key}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"astmk:{cat}:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"astmk:{cat}:{page + 1}")
    kb.button(text="⬅️ Активы", callback_data="ast")
    kb.adjust(*([1] * len(rows)), 5, 2, 1)
    await reply(c, f"🏪 <b>Рынок активов</b> · {total} объявлений", kb.as_markup(), image="assets")


@router.callback_query(F.data.startswith("astl:"))
async def cb_listing(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if raw.isdigit():
        await _listing(c, db, int(raw))


@router.callback_query(F.data.startswith("astlbuy:"))
async def cb_lbuy_confirm(c: CallbackQuery):
    lid = c.data.split(":", 1)[1]
    await reply(c, f"🛒 <b>Подтверди покупку</b> объявления #{esc(lid)}. Деньги спишутся сразу.", confirm_kb(f"astlbuyok:{lid}", f"astl:{lid}", "✅ Купить"), image="assets")


@router.callback_query(F.data.startswith("astlbuyok:"))
async def cb_lbuy(c: CallbackQuery, db):
    lid = int(c.data.split(":", 1)[1])
    try:
        a, row = await db.tx(assets.buy_listing, c.from_user.id, lid)
    except GameError as e:
        await alert(c, str(e))
        return
    await notify(c.bot, [(row["seller_id"], f"✅ Ваш актив «{a['type_name']}» #{a['id']} продан за {money(row['price'])} (комиссия {ASSET_FEE_PCT}%).")])
    await c.answer("Актив куплен!")
    await _card(c, db, a["id"], "🎉 Покупка завершена!\n\n")


@router.callback_query(F.data.startswith("astlc:"))
async def cb_lcancel(c: CallbackQuery, db):
    lid = int(c.data.split(":", 1)[1])
    try:
        await db.tx(assets.cancel_listing, c.from_user.id, lid)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Объявление снято")
    await _listing(c, db, lid)


@router.callback_query(F.data == "astls")
async def cb_my_listings(c: CallbackQuery, db):
    rows = await db.read(assets.my_listings, c.from_user.id)
    await reply(c, "🧾 <b>Мои объявления</b>\n" + ("Нет активных." if not rows else "Нажми, чтобы открыть."),
                _kb([(f"#{r['id']} {r['type_name']} #{r['asset_id']} · {gshort(r['price'])}", f"astl:{r['id']}") for r in rows]), image="assets")


@router.callback_query(F.data == "astreg")
async def cb_registry(c: CallbackQuery, db):
    data = await db.read(assets.registry)
    lines = ["📖 <b>Реестр GURO: ограниченные активы</b>", "Экземпляров больше не станет: лимит серии защищён."]
    for t, owners in data:
        lines.append(f"{SEP}\n{ICON.get(t['rarity'], '')} <b>{esc(t['name'])}</b> — выпущено {t['minted']}/{t['limit_total']} · {gshort(t['price'])}")
        for o in owners:
            lines.append(f"  №{o['serial']}: {esc(clip(o['first_name'] or o['owner_id'], 16))} · ур.{o['level']} · {STATUS.get(o['status'], o['status'])} (#{o['id']})")
        if not owners:
            lines.append("  ещё не продан")
    await reply(c, "\n".join(lines)[:3900], _kb([]), image="assets")


# ---------- аукцион и передача ----------
@router.message(Command("astaucnew"))
async def cmd_auction(m: Message, db):
    parts = (m.text or "").split()[1:]
    opts, words = {}, []
    for p in parts:
        key, sep, val = p.partition("=")
        if sep and key.lower() in ("выкуп", "резерв", "buyout", "reserve"):
            opts["buyout" if key.lower() in ("выкуп", "buyout") else "reserve"] = parse_amount(val)
        else:
            words.append(p)
    if len(words) < 3 or not words[0].isdigit() or parse_amount(words[1]) is None or not words[2].isdigit() or any(v is None for v in opts.values()):
        await m.answer("Формат: /astaucnew НОМЕР СТАРТ ЧАСЫ [выкуп=N] [резерв=N] [текст]\nПример: /astaucnew 4 50m 72 выкуп=500m резерв=120m")
        return
    try:
        aid = await db.tx(auction.create_asset, m.from_user.id, int(words[0]), parse_amount(words[1]), int(words[2]), opts.get("buyout"), opts.get("reserve"), " ".join(words[3:]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"✅ Лот #{aid} выставлен на мега-аукцион. Открыть: /lot {aid}")


@router.message(Command("sendasset"))
async def cmd_send(m: Message, db):
    p = (m.text or "").split()[1:]
    reply_msg = getattr(m, "reply_to_message", None)
    target = reply_msg.from_user.id if reply_msg is not None and getattr(reply_msg, "from_user", None) else (int(p[1]) if len(p) >= 2 and p[1].isdigit() else None)
    if not p or not p[0].isdigit() or target is None:
        await m.answer("Формат: /sendasset НОМЕР — ответом на сообщение игрока, или /sendasset НОМЕР ID")
        return
    try:
        a = await db.tx(assets.transfer, m.from_user.id, target, int(p[0]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"🏭 Актив «{esc(a['type_name'])}» #{a['id']} передан игроку {esc(clip(a['owner_name'] or target, 16))}.")
    await notify(m.bot, [(target, f"🏭 Вам передали актив «{a['type_name']}» #{a['id']}.")])
