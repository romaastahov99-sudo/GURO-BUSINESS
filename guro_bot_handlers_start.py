from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from guro_bot_common import reply, show
from guro_bot_keyboards import main_kb
import guro_admin_perms as perms
import guro_game_players as players
from guro_fmt import esc

router = Router()


async def _staff(db, uid) -> bool:
    return await db.read(lambda conn, u: perms.role_of(conn, u) is not None, uid)

WELCOME = (
    "🌐 <b>GURO BUSINESS</b>\nДобро пожаловать в деловой мир!\n\n"
    "Развивайся, добывай ресурсы, покупай предприятия, открывай новые города "
    "и соревнуйся с другими игроками.\n\n"
    "🎁 На старте у тебя 1 000 G. Нажми кнопку ниже."
)


@router.message(CommandStart())
async def start(m: Message, command: CommandObject, db, is_new: bool = False):
    staff = await _staff(db, m.from_user.id)
    text = WELCOME
    arg = (command.args or "").strip()
    if is_new and arg.isdigit():
        if await db.tx(players.apply_referral, m.from_user.id, int(arg)):
            text += "\n\n🤝 Бонус за приглашение начислен: +250 G."
    await reply(m, text, main_kb(staff), image="main")


@router.message(Command("menu"))
async def menu(m: Message, db):
    await reply(m, "🌐 <b>Главное меню GURO BUSINESS</b>", main_kb(await _staff(db, m.from_user.id)), image="main")


@router.message(Command("myid"))
async def myid(m: Message):
    await m.answer(f"Твой Telegram ID: <code>{m.from_user.id}</code>")


@router.callback_query(F.data == "home")
async def cb_home(c: CallbackQuery, db):
    await reply(c, "🌐 <b>Главное меню GURO BUSINESS</b>", main_kb(await _staff(db, c.from_user.id)), image="main")
