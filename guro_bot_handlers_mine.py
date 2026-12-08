from aiogram import Router, F
from aiogram.filters import Command

from guro_bot_common import fail, levelup_text, reply
from guro_bot_keyboards import main_kb
from guro_errors import GameError
from guro_fmt import esc
import guro_game_mining as mining
from guro_game_data import COOLDOWN, MINE_XP

router = Router()


@router.message(Command("mine"))
@router.callback_query(F.data == "mine")
async def mine_screen(event, db):
    events = []
    try:
        item, qty = await db.tx(mining.mine, event.from_user.id, events=events)
    except GameError as e:
        await fail(event, str(e))
        return
    text = (f"⛏ <b>Добыча завершена!</b>\nТы добыл: <b>{esc(item)} × {qty}</b>\n⭐ +{MINE_XP} XP\n\n"
            f"Следующая добыча через {COOLDOWN} секунд." + levelup_text(events))
    await reply(event, text, main_kb(), image="mine")
