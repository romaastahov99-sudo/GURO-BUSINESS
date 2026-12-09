import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_bot_media as media
from guro_bot_common import alert, fail, notify, render, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, fmt_wait, gshort, money, parse_amount
import guro_game_auction as auction
import guro_game_catalog as catalog
from guro_game_data import AUCTION_BID_CANCEL_LOCK, AUCTION_FEE_PCT, AUCTION_HOURS, AUCTION_MAX_ACTIVE, PAGE_SIZE

router = Router()
IMG = "auction"
SORT_NAMES = {"end": "скоро конец", "new": "новые", "price": "дороже", "cheap": "дешевле"}
STATUS = {"sold": "✅ продан", "unsold": "⌛ не продан", "cancelled": "❌ снят", "active": "🟢 идёт"}


def _kb(rows, back=("⬅️ Аукцион", "auc"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


async def _settle(db, bot) -> None:
    """Ленивое завершение лотов + уведомления (параллельно работает фоновый цикл)."""
    notes = await db.tx(auction.settle_due)
    if notes:
        await notify(bot, notes)


def _bot(event):
    return event.bot


# ---------- главная ----------
@router.message(Command("auction"))
@router.callback_query(F.data == "auc")
async def auction_home(event, db):
    await _settle(db, _bot(event))
    uid = event.from_user.id
    rows, total = await db.read(auction.active_page, "all", "end", 0, 1)
    mine = await db.read(auction.my_lots, uid, 20)
    bids = await db.read(auction.my_bids, uid)
    cats = await db.read(auction.categories)
    text = (f"🔨 <b>Аукцион GURO</b>\nАктивных лотов: <b>{total}</b>\nТвои лоты: {sum(1 for a in mine if a['status'] == 'active')} · "
            f"твои ставки: {len(bids)}\n{SEP}\nКомиссия продавца {AUCTION_FEE_PCT}%. Предмет на время торгов хранится в эскроу, "
            f"деньги лидера резервируются.\nВыставить: /aucnew — подробности в «Как выставить».")
    kb = InlineKeyboardBuilder()
    kb.button(text="📋 Все лоты", callback_data="aucl:all:end:0")
    for c in cats[:4]:
        kb.button(text=f"📂 {c}", callback_data=f"aucl:{c}:end:0")
    kb.button(text="🧾 Мои лоты", callback_data="aucm")
    kb.button(text="🎯 Мои ставки", callback_data="aucb")
    kb.button(text="📜 История", callback_data="auch")
    kb.button(text="🏆 Рекорды", callback_data="auchr")
    kb.button(text="➕ Как выставить", callback_data="auchelp")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1, 2, 2, 2, 2, 1)
    await reply(event, text, kb.as_markup(), image=IMG)


HELP_TEXT = (
    "➕ <b>Как выставить лот</b>\n/aucnew ПРЕДМЕТ КОЛ-ВО СТАРТ ЧАСЫ [выкуп=N] [резерв=N] [текст]\n"
    f"Часы: {', '.join(str(h) for h in AUCTION_HOURS)}. Суммы можно писать 5k, 1.5m.\n"
    "Пример: /aucnew Золото 4 1k 24 выкуп=20k резерв=8k\n"
    f"• Одновременно не больше {AUCTION_MAX_ACTIVE} лотов.\n"
    "• Резервная цена: если лидер её не достиг, лот не продаётся, все деньги возвращаются.\n"
    "• Без резервной цены торги обязывают продать лучшему участнику: снять лот со ставкой нельзя.\n"
    "• Ставка в последние 2 минуты продлевает торги на 2 минуты.\n"
    f"• Свою ставку нельзя отменять за {AUCTION_BID_CANCEL_LOCK // 60} минут до конца.\n"
    "Ставка: /bid НОМЕР СУММА · карточка: /lot НОМЕР · поиск: /aucfind текст")


@router.callback_query(F.data == "auchelp")
async def cb_help(c: CallbackQuery):
    await reply(c, HELP_TEXT, _kb([]), image=IMG)


# ---------- списки ----------
def _lot_button(a, now) -> str:
    price = a["current_bid"] if a["current_bid"] is not None else a["start_price"]
    return f"#{a['id']} {clip(a['item_name'], 14)}×{a['qty']} · {gshort(price)} · {fmt_wait(a['ends_at'] - now)}"


async def _show_list(event, db, category, sort, page, query=None):
    await _settle(db, _bot(event))
    now = int(time.time())
    rows, total = await db.read(auction.active_page, category, sort, page, PAGE_SIZE, query)
    title = f"📋 <b>Лоты</b> · {esc(category)} · {SORT_NAMES.get(sort, sort)}" + (f" · «{esc(query)}»" if query else "")
    lines = [title, f"Найдено: {total}. Нажми на лот, чтобы открыть."]
    kb = InlineKeyboardBuilder()
    for a in rows:
        kb.button(text=_lot_button(a, now), callback_data=f"auc:{a['id']}")
    for key, label in (("end", "⏱"), ("new", "🆕"), ("price", "⬆️"), ("cheap", "⬇️")):
        kb.button(text=("•" if key == sort else "") + label, callback_data=f"aucl:{category}:{key}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"aucl:{category}:{sort}:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"aucl:{category}:{sort}:{page + 1}")
    kb.button(text="⬅️ Аукцион", callback_data="auc")
    kb.adjust(*([1] * len(rows)), 4, 2, 1)
    await reply(event, "\n".join(lines), kb.as_markup(), image=IMG)


@router.callback_query(F.data.startswith("aucl:"))
async def cb_list(c: CallbackQuery, db):
    _, cat, sort, page = c.data.split(":")
    await _show_list(c, db, cat, sort if sort in auction.SORTS else "end", int(page))


@router.message(Command("aucfind"))
async def cmd_find(m: Message, db):
    q = " ".join((m.text or "").split()[1:])
    if not q:
        await m.answer("Формат: /aucfind название предмета")
        return
    await _show_list(m, db, "all", "end", 0, q)


# ---------- карточка лота ----------
def _lot_text(a, uid, bids=None) -> str:
    now = int(time.time())
    left = a["ends_at"] - now
    price = a["current_bid"]
    lines = [
        f"🔨 <b>Лот #{a['id']}</b> · {esc(a['item_name'])} × {a['qty']} · {esc(catalog.RARITY_TITLES.get(a['rarity'], a['rarity']))}",
        f"👤 Продавец: {esc(clip(a['seller_name'] or a['seller_id'], 20))}",
        SEP,
        f"🏁 Старт: {gshort(a['start_price'])} · шаг: {gshort(a['min_step'])}",
        f"💰 Текущая ставка: <b>{gshort(price) if price is not None else 'нет'}</b>"
        + (f" ({esc(clip(a['bidder_name'] or a['current_bidder'], 16))})" if a["current_bidder"] else ""),
        f"📈 Следующая от: <b>{gshort(auction.min_next(a))}</b>",
        f"👥 Ставок сделано: {a['bid_count']}",
    ]
    if a["kind"] == "car":
        lines.insert(2, f"🚗 Экземпляр #{a['car_id']}" + (f" · серия {a['car_serial']}/{a['car_limit']}" if a["car_limit"] else "") + " · /car " + str(a["car_id"]))
    if a["buyout_price"]:
        lines.append(f"🛒 Выкуп: <b>{gshort(a['buyout_price'])}</b>")
    state = auction.reserve_state(a)
    lines.append({"none": "🔓 Без резервной цены: лидер получит лот", "met": "✅ Резервная цена достигнута",
                  "not_met": "⏳ Резервная цена ещё не достигнута"}[state])
    if a["status"] == "active":
        lines.append(f"⏱ Осталось: <b>{fmt_wait(left) if left > 0 else 'идёт завершение'}</b>")
    else:
        lines.append(f"{STATUS.get(a['status'], a['status'])}" + (f" за {gshort(a['final_price'])}" if a["final_price"] else "")
                     + (f" · {esc(a['end_reason'])}" if a["end_reason"] else ""))
    if a["note"]:
        lines.append(f"📝 {esc(a['note'])}")
    if uid == a["seller_id"]:
        lines.append("Это твой лот.")
    elif uid == a["current_bidder"]:
        lines.append("🥇 Твоя ставка лидирует.")
    return "\n".join(lines)


def _lot_kb(a, uid):
    kb = InlineKeyboardBuilder()
    aid = a["id"]
    n = 0
    if a["status"] == "active":
        if uid != a["seller_id"]:
            need = auction.min_next(a)
            kb.button(text=f"➕ Ставка {gshort(need)}", callback_data=f"aucbid:{aid}:min")
            for mode, label in (("p10", "+10%"), ("p25", "+25%"), ("x2", "×2")):
                kb.button(text=label, callback_data=f"aucbid:{aid}:{mode}")
            n = 4
            if a["buyout_price"]:
                kb.button(text=f"🛒 Выкупить {gshort(a['buyout_price'])}", callback_data=f"aucbuy:{aid}")
            if uid == a["current_bidder"]:
                kb.button(text="↩️ Отменить мою ставку", callback_data=f"aucc:{aid}")
        else:
            kb.button(text="❌ Снять с торгов", callback_data=f"aucw:{aid}")
    kb.button(text="📜 Ставки", callback_data=f"aucbh:{aid}")
    kb.button(text="🔄 Обновить", callback_data=f"auc:{aid}")
    kb.button(text="⬅️ Лоты", callback_data="aucl:all:end:0")
    kb.adjust(*([n] if n else []), 1, 1, 2, 1) if n else kb.adjust(1)
    return kb.as_markup()


async def _show_lot(event, db, aid, prefix=""):
    await _settle(db, _bot(event))
    a = await db.read(auction.get, aid)
    if a is None:
        await fail(event, "Лот не найден.")
        return
    key = f"car_{a['model_id']}" if a["kind"] == "car" and media.has(f"car_{a['model_id']}") else IMG
    await reply(event, prefix + _lot_text(a, event.from_user.id), _lot_kb(a, event.from_user.id), image=key)


@router.callback_query(F.data.startswith("auc:"))
async def cb_lot(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if raw.isdigit():
        await _show_lot(c, db, int(raw))


@router.message(Command("lot"))
async def cmd_lot(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /lot НОМЕР")
        return
    await _show_lot(m, db, int(p[0]))


# ---------- ставки ----------
def _amount_for(a, mode: str) -> int:
    need = auction.min_next(a)
    base = a["current_bid"] if a["current_bid"] is not None else a["start_price"]
    return {"min": need, "p10": max(need, base + base // 10), "p25": max(need, base + base // 4), "x2": max(need, base * 2)}.get(mode, need)


@router.callback_query(F.data.startswith("aucbid:"))
async def cb_bid(c: CallbackQuery, db):
    _, aid, mode = c.data.split(":")
    a = await db.read(auction.get, int(aid))
    if a is None:
        await alert(c, "Лот не найден")
        return
    notes = []
    try:
        res = await db.tx(auction.bid, c.from_user.id, int(aid), _amount_for(a, mode), notes=notes)
    except GameError as e:
        await alert(c, str(e))
        await _show_lot(c, db, int(aid))
        return
    await notify(c.bot, notes)
    await c.answer(f"Ставка принята: {gshort(res['current_bid'])}" if res["status"] == "active" else "Лот выкуплен!")
    await _show_lot(c, db, int(aid))


@router.message(Command("bid"))
async def cmd_bid(m: Message, db):
    p = (m.text or "").split()[1:]
    amount = parse_amount(p[1]) if len(p) >= 2 else None
    if not p or not p[0].isdigit() or amount is None:
        await m.answer("Формат: /bid НОМЕР СУММА (например /bid 12 5k)")
        return
    notes = []
    try:
        res = await db.tx(auction.bid, m.from_user.id, int(p[0]), amount, notes=notes)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, notes)
    await m.answer("Ставка принята." if res["status"] == "active" else "🛒 Лот выкуплен!")
    await _show_lot(m, db, int(p[0]))


@router.callback_query(F.data.startswith("aucbuy:"))
async def cb_buy_confirm(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    a = await db.read(auction.get, aid)
    if a is None or not a["buyout_price"]:
        await alert(c, "Выкуп недоступен")
        return
    await render(c, f"🛒 <b>Выкуп лота #{aid}</b>\n{esc(a['item_name'])} × {a['qty']}\nЦена: {money(a['buyout_price'])}\n"
                    "Торги завершатся сразу, остальные ставки вернутся.",
                 confirm_kb(f"aucbuyok:{aid}", f"auc:{aid}", "✅ Выкупить"), image=IMG)
    await c.answer()


@router.callback_query(F.data.startswith("aucbuyok:"))
async def cb_buy(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    notes = []
    try:
        await db.tx(auction.buyout, c.from_user.id, aid, notes=notes)
    except GameError as e:
        await alert(c, str(e))
        await _show_lot(c, db, aid)
        return
    await notify(c.bot, notes)
    await c.answer("Лот выкуплен!")
    await _show_lot(c, db, aid, "🏆 Покупка завершена!\n\n")


@router.callback_query(F.data.startswith("aucc:"))
async def cb_cancel_bid_confirm(c: CallbackQuery):
    aid = int(c.data.split(":", 1)[1])
    await render(c, f"↩️ <b>Отменить ставку на лот #{aid}?</b>\nДеньги вернутся сразу. За {AUCTION_BID_CANCEL_LOCK // 60} минут до конца торгов отмена закрыта.",
                 confirm_kb(f"auccok:{aid}", f"auc:{aid}", "✅ Отменить ставку"), image=IMG)
    await c.answer()


@router.callback_query(F.data.startswith("auccok:"))
async def cb_cancel_bid(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    notes = []
    try:
        await db.tx(auction.cancel_bid, c.from_user.id, aid, notes=notes)
    except GameError as e:
        await alert(c, str(e))
        await _show_lot(c, db, aid)
        return
    await notify(c.bot, notes)
    await c.answer("Ставка отменена, деньги возвращены")
    await _show_lot(c, db, aid)


@router.callback_query(F.data.startswith("aucw:"))
async def cb_withdraw_confirm(c: CallbackQuery):
    aid = int(c.data.split(":", 1)[1])
    await render(c, f"❌ <b>Снять лот #{aid} с торгов?</b>\nПредмет вернётся к тебе, ставка лидера — ему. Если уже есть ставка без резервной цены, снять нельзя.",
                 confirm_kb(f"aucwok:{aid}", f"auc:{aid}", "✅ Снять"), image=IMG)
    await c.answer()


@router.callback_query(F.data.startswith("aucwok:"))
async def cb_withdraw(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    notes = []
    try:
        await db.tx(auction.withdraw, c.from_user.id, aid, "по решению продавца", notes=notes)
    except GameError as e:
        await alert(c, str(e))
        await _show_lot(c, db, aid)
        return
    await notify(c.bot, notes)
    await c.answer("Лот снят, предмет возвращён")
    await _show_lot(c, db, aid)


@router.callback_query(F.data.startswith("aucbh:"))
async def cb_bid_history(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    rows = await db.read(auction.bids_of, aid, 10)
    names = {"active": "лидер", "outbid": "перебита", "raised": "повышена", "cancelled": "отменена", "won": "победа", "refunded": "возврат"}
    lines = [f"📜 <b>Ставки по лоту #{aid}</b>"] + [
        f"{time.strftime('%d.%m %H:%M', time.localtime(r['created_at']))} · {esc(clip(r['first_name'] or r['user_id'], 14))}: {money(r['amount'])} · {names.get(r['status'], r['status'])}"
        for r in rows] or ["Ставок не было."]
    await reply(c, "\n".join(lines), _kb([("⬅️ Лот", f"auc:{aid}")], back=None), image=IMG)


# ---------- мои лоты / ставки / история ----------
@router.callback_query(F.data == "aucm")
async def cb_mine(c: CallbackQuery, db):
    await _settle(db, c.bot)
    rows = await db.read(auction.my_lots, c.from_user.id, 10)
    now = int(time.time())
    items = [(f"{STATUS.get(a['status'], a['status'])} #{a['id']} {clip(a['item_name'], 12)}×{a['qty']} · {gshort(a['current_bid'] or a['start_price'])}", f"auc:{a['id']}") for a in rows]
    await reply(c, "🧾 <b>Мои лоты</b>\n" + ("Пока нет. Выставить: /aucnew" if not rows else "Нажми, чтобы открыть."), _kb(items), image=IMG)


@router.callback_query(F.data == "aucb")
async def cb_bids(c: CallbackQuery, db):
    await _settle(db, c.bot)
    rows = await db.read(auction.my_bids, c.from_user.id)
    now = int(time.time())
    items = [(f"#{a['id']} {clip(a['item_name'], 12)}×{a['qty']} · {gshort(a['current_bid'])} · {fmt_wait(a['ends_at'] - now)}", f"auc:{a['id']}") for a in rows]
    await reply(c, "🎯 <b>Мои ставки</b>\n" + ("Лидирующих ставок нет." if not rows else "Ты лидируешь в этих лотах. Деньги зарезервированы.\nПеребитую ставку система вернула автоматически."), _kb(items), image=IMG)


@router.callback_query(F.data == "auch")
async def cb_history(c: CallbackQuery, db):
    rows = await db.read(auction.history, c.from_user.id, 10)
    items = [(f"{STATUS.get(a['status'], a['status'])} #{a['id']} {clip(a['item_name'], 12)}×{a['qty']} · {gshort(a['final_price'] or a['start_price'])}", f"auc:{a['id']}") for a in rows]
    await reply(c, "📜 <b>Моя история аукциона</b>\n" + ("Завершённых торгов пока нет." if not rows else "Последние 10."), _kb(items), image=IMG)


@router.callback_query(F.data == "auchr")
async def cb_records(c: CallbackQuery, db):
    rows = await db.read(auction.history, None, 10)
    lines = ["🏆 <b>Самые дорогие продажи GURO</b>"] + [
        f"{i}. {esc(a['item_name'])} × {a['qty']} — <b>{gshort(a['final_price'])}</b> · продавец {esc(clip(a['seller_name'] or a['seller_id'], 14))}" for i, a in enumerate(rows, 1)]
    if not rows:
        lines.append("Продаж пока не было.")
    await reply(c, "\n".join(lines), _kb([]), image=IMG)


# ---------- создание лота ----------
@router.message(Command("aucnew"))
async def cmd_new(m: Message, db):
    parts = (m.text or "").split()[1:]
    opts, words = {}, []
    for p in parts:
        key, sep, val = p.partition("=")
        if sep and key.lower() in ("выкуп", "резерв", "buyout", "reserve"):
            opts["buyout" if key.lower() in ("выкуп", "buyout") else "reserve"] = parse_amount(val)
        else:
            words.append(p)
    # ПРЕДМЕТ (может быть из нескольких слов) КОЛ-ВО СТАРТ ЧАСЫ [текст]
    idx = next((i for i in range(1, len(words) - 2) if words[i].isdigit() and parse_amount(words[i + 1]) and words[i + 2].isdigit()), None)
    if idx is None or any(v is None for v in opts.values()):
        await m.answer(HELP_TEXT)
        return
    token, qty, start, hours = " ".join(words[:idx]), int(words[idx]), parse_amount(words[idx + 1]), int(words[idx + 2])
    note = " ".join(words[idx + 3:])
    try:
        aid = await db.tx(auction.create, m.from_user.id, token, qty, start, hours, opts.get("buyout"), opts.get("reserve"), note)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"✅ Лот #{aid} выставлен. Предмет передан в эскроу.")
    await _show_lot(m, db, aid)
