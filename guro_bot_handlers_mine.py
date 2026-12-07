from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from guro_bot_common import alert, show
from guro_bot_keyboards import main_kb
from guro_errors import GameError
from guro_fmt import esc
import guro_game_mining as mining
from guro_game_data import COOLDOWN, MINE_XP

router = Router()


@router.callback_query(F.data == "mine")
async def cb_mine(c: CallbackQuery, db):
    try:
        item, qty = await db.tx(mining.mine, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await show(
        c,
        f"⛏ <b>Добыча завершена!</b>\nТы добыл: <b>{esc(item)} × {qty}</b>\n⭐ +{MINE_XP} XP\n\n"
        f"Следующая добыча через {COOLDOWN} секунд.",
        main_kb(),
    )
    await c.answer("Ресурсы добавлены в инвентарь!")


@router.message(Command("mine"))
async def cmd_mine(m: Message, db):
    try:
        item, qty = await db.tx(mining.mine, m.from_user.id)
    except GameError as e:
        await m.answer(f"⏳ {esc(e)}")
        return
    await m.answer(f"⛏ Добыто: {esc(item)} ×{qty}. +{MINE_XP} XP")
