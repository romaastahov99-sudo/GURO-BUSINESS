from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery

from guro_bot_common import alert, levelup_text, render, reply, show
from guro_bot_keyboards import business_kb, confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, esc, gshort, money
import guro_game_businesses as businesses
import guro_game_economy as economy
from guro_game_data import BUSINESSES

router = Router()


def _screen(user, owned) -> str:
    per_hour = sum(g["per_hour"] for g in owned)
    pending = sum(g["pending"] for g in owned)
    lines = ["🏪 <b>Бизнес-центр</b>", f"💰 Баланс: <b>{gshort(user['balance'])}</b>", SEP, "<b>🏢 Твои предприятия</b>"]
    if owned:
        for g in owned:
            lines.append(f"• {esc(g['name'])} ×{g['count']} — +{gshort(g['per_hour'])}/час · {gshort(g['pending'])}")
        lines.append(f"📈 Всего: <b>+{gshort(per_hour)}/час</b> · накоплено <b>{gshort(pending)}</b>")
    else:
        lines.append("Пока нет ни одного. Купи первое!")
    lines += [SEP, "<b>🛒 Магазин</b>"]
    for name, spec in BUSINESSES.items():
        payback = spec["price"] / spec["income"]
        lines.append(f"• {esc(name)} — {gshort(spec['price'])} → +{gshort(spec['income'])}/час (окупится за ~{payback:.0f} ч)")
    lines += [SEP, "Доход копится каждый час, до 24 часов за один сбор."]
    return "\n".join(lines)


async def _data(db, uid):
    return await db.read(lambda conn, u: (economy.require_user(conn, u), businesses.summary(conn, u)), uid)


@router.message(Command("business"))
@router.callback_query(F.data == "business")
async def business_screen(event, db):
    user, owned = await _data(db, event.from_user.id)
    await reply(event, _screen(user, owned), business_kb(), image="business")


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_confirm(c: CallbackQuery):
    name = c.data.split(":", 1)[1]
    spec = BUSINESSES.get(name)
    if spec is None:
        await alert(c, "Нет такого бизнеса")
        return
    await render(
        c,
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
        user, owned = await _data(db, c.from_user.id)
        await render(c, _screen(user, owned), business_kb(), image="business")
        return
    user, owned = await _data(db, c.from_user.id)
    await render(c, f"✅ Куплено: <b>{esc(name)}</b>{levelup_text(events)}\n\n" + _screen(user, owned), business_kb(), image="business")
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
    user, owned = await _data(db, c.from_user.id)
    await render(c, f"💵 Собрано: <b>{gshort(total)}</b>{levelup_text(events)}\n\n" + _screen(user, owned), business_kb(), image="business")
    await c.answer(f"Получено {money(total)}")
