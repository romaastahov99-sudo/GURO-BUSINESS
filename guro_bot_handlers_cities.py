from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery

from guro_bot_common import alert, render, reply, show
from guro_bot_keyboards import cities_kb, confirm_kb
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_cities as cities
import guro_game_economy as economy
from guro_game_data import BRANCH_BONUS, CITIES

router = Router()


async def _screen(db, uid):
    user = await db.read(economy.require_user, uid)
    lines = ["🏙 <b>Города</b>", f"Твой город: {esc(user['city'])}", ""]
    for name, spec in CITIES.items():
        lines.append(f"• <b>{esc(name)}</b> — {money(spec['cost'])} · бизнес +{BRANCH_BONUS.get(name, 0)}%. {esc(spec['desc'])}")
    return "\n".join(lines), cities_kb(user["city"])


@router.message(Command("city"))
@router.callback_query(F.data == "cities")
async def cities_screen(event, db):
    text, kb = await _screen(db, event.from_user.id)
    await reply(event, text, kb, image="cities")


@router.callback_query(F.data.startswith("city:"))
async def cb_city_confirm(c: CallbackQuery):
    city = c.data.split(":", 1)[1]
    spec = CITIES.get(city)
    if spec is None:
        await alert(c, "Неизвестный город")
        return
    await show(
        c,
        f"🚚 <b>Переезд</b>\nГород: {esc(city)}\nСтоимость: {money(spec['cost'])}",
        confirm_kb(f"cityok:{city}", "cities", "✅ Переехать"),
    )
    await c.answer()


@router.callback_query(F.data.startswith("cityok:"))
async def cb_city(c: CallbackQuery, db):
    city = c.data.split(":", 1)[1]
    try:
        await db.tx(cities.move, c.from_user.id, city)
    except GameError as e:
        await alert(c, str(e))
    else:
        await c.answer(f"Ты переехал в {city}!")
    text, kb = await _screen(db, c.from_user.id)
    await render(c, text, kb, image="cities")
