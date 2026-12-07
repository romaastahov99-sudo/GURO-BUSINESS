from aiogram import F, Router
from aiogram.types import CallbackQuery

from guro_bot_common import alert, show
from guro_bot_keyboards import business_kb, confirm_kb
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_businesses as businesses
import guro_game_economy as economy
from guro_game_data import BUSINESSES

router = Router()


def _screen(user, owned) -> str:
    lines = ["🏪 <b>Бизнес-центр</b>", f"Твой баланс: {money(user['balance'])}", "",
             "<b>Доступные предприятия:</b>"]
    for name, spec in BUSINESSES.items():
        lines.append(f"• {esc(name)}: цена {money(spec['price'])}, доход {money(spec['income'])} в час")
    lines += ["", "<b>🏢 Твои предприятия:</b>"]
    if owned:
        for g in owned:
            lines.append(
                f"• {esc(g['name'])} ×{g['count']} (ур. {', '.join(map(str, g['levels']))}) — "
                f"{money(g['per_hour'])}/час, накоплено {money(g['pending'])}"
            )
    else:
        lines.append("Пока нет ни одного. Купи первое!")
    lines += ["", "Доход копится каждый час, максимум за 24 часа за один сбор."]
    return "\n".join(lines)


async def _render(c: CallbackQuery, db):
    user, owned = await db.read(lambda conn, uid: (economy.require_user(conn, uid), businesses.summary(conn, uid)),
                                c.from_user.id)
    await show(c, _screen(user, owned), business_kb())


@router.callback_query(F.data == "business")
async def cb_business(c: CallbackQuery, db):
    await _render(c, db)
    await c.answer()


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_confirm(c: CallbackQuery):
    name = c.data.split(":", 1)[1]
    spec = BUSINESSES.get(name)
    if spec is None:
        await alert(c, "Нет такого бизнеса")
        return
    await show(
        c,
        f"🛒 <b>Подтверди покупку</b>\n{esc(name)}\nЦена: {money(spec['price'])}\n"
        f"Доход: {money(spec['income'])} в час",
        confirm_kb(f"buyok:{name}", "business", "✅ Купить"),
    )
    await c.answer()


@router.callback_query(F.data.startswith("buyok:"))
async def cb_buy(c: CallbackQuery, db):
    name = c.data.split(":", 1)[1]
    try:
        await db.tx(businesses.buy, c.from_user.id, name)
    except GameError as e:
        await alert(c, str(e))
        await _render(c, db)
        return
    await c.answer(f"Куплено: {name}!")
    await _render(c, db)


@router.callback_query(F.data == "collect")
async def cb_collect(c: CallbackQuery, db):
    try:
        total = await db.tx(businesses.collect, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    if total:
        await c.answer(f"Получено {money(total)}")
    else:
        await alert(c, "Пока нет дохода. Доход начисляется раз в час.")
    await _render(c, db)
