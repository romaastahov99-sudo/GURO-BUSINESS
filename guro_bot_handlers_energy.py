import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_service as service
from guro_bot_common import alert, fail, notify, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, gshort, money, parse_amount
import guro_game_catalog as catalog
import guro_game_inventory as inventory
import guro_game_market as market
from guro_game_data import ENERGY_ITEMS, MARKET_FEE_PCT, MARKET_MAX_OFFERS, MARKET_PAGE, SHARE_DAYS

router = Router()
NAMES = {"crude_oil": "🛢 Нефть", "gasoline": "⛽ Бензин", "diesel": "🚛 Дизель", "jet_fuel": "✈️ Авиатопливо", "fuel_oil": "🏭 Мазут", "electricity": "⚡ Энергия"}


def _kb(rows, back=("⬅️ GURO ENERGY", "eng"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


@router.message(Command("energy"))
@router.callback_query(F.data == "eng")
async def energy_home(event, db):
    uid = event.from_user.id
    ov = await db.read(market.energy_overview, uid)
    stock = await db.read(lambda c, u: {i: inventory.amount_of(c, u, i) for i in ENERGY_ITEMS}, uid)
    text = (f"⚡ <b>GURO ENERGY</b>\nТвои энергоактивы: <b>{ov['count']}</b> шт. · стоимость первой продажи {gshort(ov['value'])}\n{SEP}\n"
            "<b>Склад:</b> " + " · ".join(f"{NAMES[i].split(' ', 1)[0]} {stock[i]}" for i in ENERGY_ITEMS) + f"\n{SEP}\n"
            "Цепочка: 🛢 вышка → нефть → 🏭 НПЗ → бензин/дизель/авиатопливо/мазут → ⛽ АЗС → выручка. Электростанции дают энергию на продажу. "
            f"Оптом торгуй с другими игроками на энергорынке (комиссия {MARKET_FEE_PCT}%).")
    kb = InlineKeyboardBuilder()
    for label, data in (("🛒 Энергоактивы", "astsh:energy:0"), ("🏪 Энергорынок", "mk:all:price:0"), ("🧰 Мои активы", "astm:0"),
                        ("🔌 Энергосети", "grid"), ("📊 Доли рынка", "engsh"), ("🔨 Мега-аукцион", "aucl:asset:end:0"), ("📦 Продать товары", "sellgoods"), ("ℹ️ Как это работает", "enghelp")):
        kb.button(text=label, callback_data=data)
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(2, 2, 2, 2, 1)
    await reply(event, text, kb.as_markup(), image="energy")


HELP = ("ℹ️ <b>GURO ENERGY: как это работает</b>\n1. Купи вышку (⛏ копит нефть) или электростанцию (копит энергию) в «Энергоактивах». Серии вышек и крупных объектов ограничены.\n"
        "2. Нефть перерабатывает НПЗ: бензин, дизель (малый НПЗ) и ещё авиатопливо и мазут (крупный НПЗ).\n"
        "3. АЗС покупает топливо и превращает его в выручку G.\n"
        "4. Продавай и покупай товары у других игроков: /mksell ТОВАР КОЛ-ВО ЦЕНА_ЗА_ШТУКУ, /mkbuy НОМЕР КОЛ-ВО, /market.\n"
        f"Товар в предложении лежит в эскроу; одновременно до {MARKET_MAX_OFFERS} предложений; комиссия {MARKET_FEE_PCT}% с продавца.\n"
        f"Доля рынка считается только по реальному производству за {SHARE_DAYS} дней — сделки между своими аккаунтами её не меняют.")


@router.callback_query(F.data == "enghelp")
async def cb_help(c: CallbackQuery):
    await reply(c, HELP, _kb([]), image="energy")


# ---------- рынок ----------
async def _market(event, db, item, sort, page):
    rows, total = await db.read(market.offers_page, item, sort, page)
    lines = [f"🏪 <b>Энергорынок</b> · {NAMES.get(item, 'все товары')} · предложений: {total}"]
    if item != "all":
        st = await db.read(market.price_stats, item)
        lines.append(f"Лучшая цена: <b>{money(st['ask']) if st['ask'] else '—'}</b> · последняя сделка: {money(st['last']) if st['last'] else '—'} · "
                     f"за сутки продано {st['volume']} шт." + (f" (в среднем {money(st['avg'])})" if st["avg"] else ""))
    kb = InlineKeyboardBuilder()
    for o in rows:
        kb.button(text=f"#{o['id']} {clip(o['item_name'], 12)} ×{o['qty_left']} · {gshort(o['price_unit'])}/шт", callback_data=f"mko:{o['id']}")
    for key in ENERGY_ITEMS:
        kb.button(text=("•" if key == item else "") + NAMES[key].split(" ", 1)[0], callback_data=f"mk:{key}:{sort}:0")
    for key, label in (("price", "💰↑"), ("price_desc", "💰↓"), ("new", "🆕"), ("qty", "📦")):
        kb.button(text=("•" if key == sort else "") + label, callback_data=f"mk:{item}:{key}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"mk:{item}:{sort}:{page - 1}")
    if (page + 1) * MARKET_PAGE < total:
        kb.button(text="▶️", callback_data=f"mk:{item}:{sort}:{page + 1}")
    kb.button(text="🧾 Мои предложения", callback_data="mkm")
    if item != "all":
        kb.button(text="📈 История цен", callback_data=f"mkh:{item}")
    kb.button(text="⬅️ GURO ENERGY", callback_data="eng")
    kb.adjust(*([1] * len(rows)), 6, 4, 2, 1, 1, 1)
    lines.append("Выставить: /mksell ТОВАР КОЛ-ВО ЦЕНА · купить: нажми на предложение.")
    await reply(event, "\n".join(lines), kb.as_markup(), image="market")


@router.message(Command("market"))
async def cmd_market(m: Message, db):
    await _market(m, db, "all", "price", 0)


@router.callback_query(F.data.startswith("mk:"))
async def cb_market(c: CallbackQuery, db):
    _, item, sort, page = c.data.split(":")
    await _market(c, db, item if item == "all" or item in ENERGY_ITEMS else "all", sort if sort in market.SORTS else "price", int(page))


def _offer_text(o) -> str:
    return (f"🏪 <b>Предложение #{o['id']}</b>\n{esc(o['item_name'])}: осталось <b>{o['qty_left']}</b> из {o['qty_total']} шт.\n"
            f"Цена: <b>{money(o['price_unit'])}</b> за штуку · продавец {esc(clip(o['seller_name'] or o['seller_id'], 18))}\n"
            f"Статус: {esc(o['status'])}\nКомиссия {MARKET_FEE_PCT}% платит продавец.")


async def _offer(event, db, oid, prefix=""):
    o = await db.read(market.get, oid)
    if o is None:
        await fail(event, "Предложение не найдено.")
        return
    uid = event.from_user.id
    rows = []
    if o["status"] == "active":
        if o["seller_id"] == uid:
            rows.append(("❌ Снять и забрать остаток", f"mkc:{oid}"))
        else:
            for q in (1, 10, 100):
                if q < o["qty_left"]:
                    rows.append((f"🛒 Купить {q} шт. · {gshort(q * o['price_unit'])}", f"mkbuy:{oid}:{q}"))
            rows.append((f"🛒 Купить всё ({o['qty_left']}) · {gshort(o['qty_left'] * o['price_unit'])}", f"mkbuy:{oid}:{o['qty_left']}"))
    rows.append(("🔄 Обновить", f"mko:{oid}"))
    await reply(event, prefix + _offer_text(o), _kb(rows, back=("⬅️ Рынок", f"mk:{o['item_id']}:price:0")), image="market")


@router.callback_query(F.data.startswith("mko:"))
async def cb_offer(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if raw.isdigit():
        await _offer(c, db, int(raw))


@router.callback_query(F.data.startswith("mkbuy:"))
async def cb_buy_confirm(c: CallbackQuery, db):
    _, oid, qty = c.data.split(":")
    o = await db.read(market.get, int(oid))
    if o is None or o["status"] != "active":
        await alert(c, "Предложение закрыто")
        return
    qty = min(int(qty), o["qty_left"])
    await reply(c, f"🛒 <b>Подтверди покупку</b>\n{esc(o['item_name'])} × {qty}\nЦена: {money(o['price_unit'])} за шт.\nИтого: <b>{money(qty * o['price_unit'])}</b>",
                confirm_kb(f"mkbuyok:{oid}:{qty}", f"mko:{oid}", "✅ Купить"), image="market")


@router.callback_query(F.data.startswith("mkbuyok:"))
async def cb_buy(c: CallbackQuery, db):
    _, oid, qty = c.data.split(":")
    try:
        o, cost, fee = await db.tx(market.buy, c.from_user.id, int(oid), int(qty))
    except GameError as e:
        await alert(c, str(e))
        await _offer(c, db, int(oid))
        return
    await notify(c.bot, [(o["seller_id"], f"✅ Продано: {o['item_name']} × {qty} за {money(cost)} (комиссия {money(fee)}). Предложение #{oid}.")])
    await c.answer(f"Куплено: {qty} шт. за {gshort(cost)}")
    await _offer(c, db, int(oid), f"✅ Куплено {qty} шт. за {money(cost)}\n\n")


@router.callback_query(F.data.startswith("mkc:"))
async def cb_cancel(c: CallbackQuery, db):
    oid = int(c.data.split(":", 1)[1])
    try:
        await db.tx(market.cancel, c.from_user.id, oid)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Предложение снято, остаток возвращён")
    await _offer(c, db, oid)


@router.callback_query(F.data == "mkm")
async def cb_mine(c: CallbackQuery, db):
    rows = await db.read(market.my_offers, c.from_user.id)
    await reply(c, "🧾 <b>Мои предложения</b>\n" + ("Нет активных. Выставить: /mksell ТОВАР КОЛ-ВО ЦЕНА" if not rows else "Нажми, чтобы открыть."),
                _kb([(f"#{o['id']} {o['item_name']} ×{o['qty_left']} · {gshort(o['price_unit'])}", f"mko:{o['id']}") for o in rows], back=("⬅️ Рынок", "mk:all:price:0")), image="market")


@router.callback_query(F.data.startswith("mkh:"))
async def cb_history(c: CallbackQuery, db):
    item = c.data.split(":", 1)[1]
    rows = await db.read(market.trades, item, 8)
    lines = [f"📈 <b>История сделок: {esc(NAMES.get(item, item))}</b>"] + [
        f"{time.strftime('%d.%m %H:%M', time.localtime(t['created_at']))} · {t['qty']} шт. × {money(t['price_unit'])}" for t in rows] or ["Сделок пока не было."]
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Рынок", f"mk:{item}:price:0")), image="market")


@router.message(Command("mksell"))
async def cmd_sell(m: Message, db):
    p = (m.text or "").split()[1:]
    qty = int(p[-2]) if len(p) >= 3 and p[-2].isdigit() else None
    price = parse_amount(p[-1]) if len(p) >= 3 else None
    token = " ".join(p[:-2])
    if qty is None or price is None or not token:
        await m.answer("Формат: /mksell ТОВАР КОЛ-ВО ЦЕНА_ЗА_ШТУКУ (например /mksell Бензин 500 95)")
        return
    try:
        oid = await db.tx(market.create_offer, m.from_user.id, token, qty, price)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"✅ Предложение #{oid} выставлено. Товар в эскроу.")
    await _offer(m, db, oid)


@router.message(Command("mkbuy"))
async def cmd_buy(m: Message, db):
    p = (m.text or "").split()[1:]
    if len(p) < 2 or not p[0].isdigit() or not p[1].isdigit():
        await m.answer("Формат: /mkbuy НОМЕР КОЛ-ВО")
        return
    try:
        o, cost, fee = await db.tx(market.buy, m.from_user.id, int(p[0]), int(p[1]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, [(o["seller_id"], f"✅ Продано: {o['item_name']} × {p[1]} за {money(cost)} (комиссия {money(fee)}).")])
    await m.answer(f"✅ Куплено {p[1]} × {esc(o['item_name'])} за {money(cost)}.")


# ---------- доли рынка ----------
@router.callback_query(F.data == "engsh")
async def cb_shares(c: CallbackQuery, db):
    lines = [f"📊 <b>Доли рынка</b> · производство за {SHARE_DAYS} дн.", "Считается только реальная добыча и переработка."]
    for item in ENERGY_ITEMS:
        total, top = await db.read(market.shares, item)
        lines.append(f"{SEP}\n{NAMES[item]}: всего {total}")
        lines += [f"  {i}. {esc(clip(name or uid, 16))} — {pct:g}% ({q})" for i, (uid, name, q, pct) in enumerate(top[:3], 1)] or ["  производства не было"]
    await reply(c, "\n".join(lines)[:3900], _kb([]), image="energy")


# ---------- админ ----------
@router.message(Command("mkcancel"))
async def cmd_mkcancel(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /mkcancel НОМЕР [причина] — снять предложение, остаток вернуть продавцу")
        return
    notes = []
    try:
        o = await db.tx(service.market_cancel, m.from_user.id, int(p[0]), " ".join(p[1:]) or "решение администрации", notes)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, notes)
    await m.answer(f"Предложение #{o['id']} снято, {o['qty_left']} шт. возвращено продавцу.")
