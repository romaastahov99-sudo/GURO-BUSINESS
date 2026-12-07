from aiogram import F, Router
from aiogram.types import CallbackQuery

from guro_bot_common import alert, show
from guro_bot_keyboards import cities_kb, confirm_kb
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_cities as cities
import guro_game_economy as economy
from guro_game_data import CITIES

router = Router()


async def _render(c: CallbackQuery, db):
    user = await db.read(economy.require_user, c.from_user.id)
    lines = ["🏙 <b>Города</b>", f"Твой город: {esc(user['city'])}", ""]
    for name, spec in CITIES.items():
        lines.append(f"• <b>{esc(name)}</b> — {money(spec['cost'])}. {esc(spec['desc'])}")
    await show(c, "\n".join(lines), cities_kb(user["city"]))


@router.callback_query(F.data == "cities")
async def cb_cities(c: CallbackQuery, db):
    await _render(c, db)
    await c.answer()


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
        await _render(c, db)
        return
    await c.answer(f"Ты переехал в {city}!")
    await _render(c, db)
