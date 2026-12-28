from aiogram import Router, F
from aiogram.filters import Command

from guro_bot_common import fail, levelup_text, reply
from guro_bot_keyboards import main_kb
from guro_errors import GameError
from guro_fmt import esc
import guro_game_mining as mining
import guro_game_settings as settings
from guro_game_data import MINE_XP

router = Router()


@router.message(Command("mine"))
@router.callback_query(F.data == "mine")
async def mine_screen(event, db):
    events = []
    finds = []
    try:
        item, qty = await db.tx(mining.mine, event.from_user.id, events=events, finds=finds)
    except GameError as e:
        await fail(event, str(e))
        return
    cooldown = await db.read(settings.get, "mine_cooldown")
    text = (f"⛏ <b>Добыча завершена!</b>\nТы добыл: <b>{esc(item)} × {qty}</b>\n⭐ +{MINE_XP} XP\n\n"
            f"Следующая добыча через {cooldown} секунд." + "".join(f"\n\n✨ <b>Редкая находка: {f}!</b> Обменяй на кредиты: /credits" for f in finds) + levelup_text(events))
    await reply(event, text, main_kb(), image="mine")
