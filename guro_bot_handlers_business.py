from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery

from guro_bot_common import alert, levelup_text, render, reply, show
from guro_bot_keyboards import business_kb, confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, esc, gshort, money
import guro_game_businesses as businesses
import guro_game_economy as economy
from guro_game_data import BRANCH_MOVE_PCT, BUSINESSES
from aiogram.utils.keyboard import InlineKeyboardBuilder

router = Router()


def _branch_name(city) -> str:
    return city or "Головной офис"


def _screen(user, owned, branches=()) -> str:
    per_hour = sum(g["per_hour"] for g in owned)
    pending = sum(g["pending"] for g in owned)
    lines = ["🏪 <b>Бизнес-центр</b>", f"💰 Баланс: <b>{gshort(user['balance'])}</b>", SEP, "<b>🏢 Твои предприятия</b>"]
    if owned:
        for g in owned:
            lines.append(f"• {esc(g['name'])} ×{g['count']} — +{gshort(g['per_hour'])}/час · {gshort(g['pending'])}")
        lines.append(f"📈 Всего: <b>+{gshort(per_hour)}/час</b> · накоплено <b>{gshort(pending)}</b>")
        lines.append("📍 " + " · ".join(f"{esc(_branch_name(c))} ×{n} (+{b}%)" for c, n, b, _ in branches))
    else:
        lines.append("Пока нет ни одного. Купи первое!")
    bonus = businesses.city_bonus(user["city"])
    lines += [SEP, f"<b>🛒 Магазин</b> · новый филиал в г. {esc(user['city'])}: <b>+{bonus}%</b>"]
    for name, spec in BUSINESSES.items():
        payback = spec["price"] / spec["income"]
        lines.append(f"• {esc(name)} — {gshort(spec['price'])} → +{gshort(spec['income'])}/час (окупится за ~{payback:.0f} ч)")
    lines += [SEP, "Доход копится каждый час, до 24 часов за один сбор."]
    return "\n".join(lines)


async def _data(db, uid):
    return await db.read(lambda conn, u: (economy.require_user(conn, u), businesses.summary(conn, u), businesses.branches(conn, u)), uid)


@router.message(Command("business"))
@router.callback_query(F.data == "business")
async def business_screen(event, db):
    user, owned, br = await _data(db, event.from_user.id)
    await reply(event, _screen(user, owned, br), business_kb(), image="business")


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_confirm(c: CallbackQuery, db):
    name = c.data.split(":", 1)[1]
    spec = BUSINESSES.get(name)
    if spec is None:
        await alert(c, "Нет такого бизнеса")
        return
    user = await db.read(economy.require_user, c.from_user.id)
    bonus = businesses.city_bonus(user["city"])
    await render(
        c,
        f"📍 Филиал: {esc(user['city'])} (+{bonus}% → {money(businesses.hourly(name, 1, user['city']))} в час)\n"
        f"🛒 <b>Подтверди покупку</b>\n{esc(name)}\nЦена: {money(spec['price'])}\n"
        f"Доход: {money(spec['income'])} в час",
        confirm_kb(f"buyok:{name}", "business", "✅ Купить"),
        image="business",
    )
    await c.answer()


@router.callback_query(F.data.startswith("buyok:"))
async def cb_buy(c: CallbackQuery, db):
    name = c.data.split(":", 1)[1]
    events = []
    try:
        await db.tx(businesses.buy, c.from_user.id, name, events=events)
    except GameError as e:
        await alert(c, str(e))
        user, owned, br = await _data(db, c.from_user.id)
        await render(c, _screen(user, owned, br), business_kb(), image="business")
        return
    user, owned, br = await _data(db, c.from_user.id)
    await render(c, f"✅ Куплено: <b>{esc(name)}</b>{levelup_text(events)}\n\n" + _screen(user, owned, br), business_kb(), image="business")
    await c.answer(f"Куплено: {name}!")


@router.callback_query(F.data == "collect")
async def cb_collect(c: CallbackQuery, db):
    events = []
    try:
        total = await db.tx(businesses.collect, c.from_user.id, events=events)
    except GameError as e:
        await alert(c, str(e))
        return
    if not total:
        await alert(c, "Пока нет дохода. Доход начисляется раз в час.")
        return
    user, owned, br = await _data(db, c.from_user.id)
    await render(c, f"💵 Собрано: <b>{gshort(total)}</b>{levelup_text(events)}\n\n" + _screen(user, owned, br), business_kb(), image="business")
    await c.answer(f"Получено {money(total)}")


# ---------- филиалы ----------
def _move_kb(rows):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    kb.button(text="⬅️ Бизнес", callback_data="business")
    kb.adjust(1)
    return kb.as_markup()


async def _branch_screen(event, db, prefix=""):
    user, items = await db.read(lambda conn, u: (economy.require_user(conn, u), businesses.movable(conn, u)), event.from_user.id)
    city = user["city"]
    text = (f"📍 <b>Филиалы · сейчас ты в г. {esc(city)}</b> (бонус +{businesses.city_bonus(city)}%)\n"
            f"Перенос предприятия сюда стоит {BRANCH_MOVE_PCT}% его цены. Накопленный доход сначала собери.\n"
            + ("Выбери предприятие:" if items else "Переносить нечего: всё уже здесь или предприятий нет."))
    rows = [(f"#{bid} {name} · {_branch_name(old)} → {gshort(cost)}", f"bmove:{bid}") for bid, name, old, cost in items[:10]]
    await reply(event, prefix + text, _move_kb(rows), image="business")


@router.message(Command("branches"))
@router.callback_query(F.data == "branches")
async def branches_screen(event, db):
    await _branch_screen(event, db)


@router.callback_query(F.data.startswith("bmove:"))
async def cb_move_confirm(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    user, items = await db.read(lambda conn, u: (economy.require_user(conn, u), businesses.movable(conn, u)), c.from_user.id)
    item = next((x for x in items if str(x[0]) == raw), None)
    if item is None:
        await alert(c, "Предприятие не найдено")
        return
    await render(c, f"📍 <b>Перенести {esc(item[1])} #{item[0]}</b>\n{esc(_branch_name(item[2]))} → {esc(user['city'])} (+{businesses.city_bonus(user['city'])}%)\nЦена: {money(item[3])}",
                 confirm_kb(f"bmoveok:{item[0]}", "branches", "✅ Перенести"), image="business")
    await c.answer()


@router.callback_query(F.data.startswith("bmoveok:"))
async def cb_move(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    try:
        cost = await db.tx(businesses.move_branch, c.from_user.id, int(raw) if raw.isdigit() else 0)
    except GameError as e:
        await alert(c, str(e))
        return
    await _branch_screen(c, db, f"✅ Филиал перенесён за {money(cost)}.\n\n")
