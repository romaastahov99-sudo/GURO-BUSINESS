from datetime import date

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from guro_bot_common import alert, show
from guro_bot_keyboards import main_kb
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_rewards as rewards

router = Router()


@router.callback_query(F.data == "daily")
async def cb_daily(c: CallbackQuery, db):
    try:
        reward = await db.tx(rewards.claim_daily, c.from_user.id, date.today().isoformat())
    except GameError as e:
        await alert(c, str(e))
        return
    await show(c, f"🎁 Ежедневный бонус получен!\n+<b>{money(reward)}</b>", main_kb())
    await c.answer("Заглядывай завтра!")


@router.message(Command("daily"))
async def cmd_daily(m: Message, db):
    try:
        reward = await db.tx(rewards.claim_daily, m.from_user.id, date.today().isoformat())
    except GameError as e:
        await m.answer(esc(e))
        return
    await m.answer(f"🎁 Получено {money(reward)}")
