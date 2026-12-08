from datetime import date

from aiogram import F, Router
from aiogram.filters import Command

from guro_bot_common import fail, levelup_text, reply
from guro_bot_keyboards import main_kb
from guro_errors import GameError
from guro_fmt import money
import guro_game_rewards as rewards

router = Router()


@router.message(Command("daily"))
@router.callback_query(F.data == "daily")
async def daily_screen(event, db):
    events = []
    try:
        reward = await db.tx(rewards.claim_daily, event.from_user.id, date.today().isoformat(), events=events)
    except GameError as e:
        await fail(event, str(e))
        return
    await reply(event, f"🎁 Ежедневный бонус получен!\n+<b>{money(reward)}</b>" + levelup_text(events), main_kb(), image="daily")
