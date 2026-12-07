from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from guro_bot_common import show
from guro_bot_keyboards import main_kb
from guro_fmt import esc, money
import guro_game_players as players

router = Router()


def render_profile(user, owned) -> str:
    lines = [
        f"👤 <b>{esc(user['first_name'] or 'Игрок')}</b>",
        f"🆔 <code>{user['user_id']}</code>",
        f"🏙 Город: <b>{esc(user['city'])}</b>",
        f"⭐ Уровень: <b>{user['level']}</b> · XP: {user['xp']}",
        f"💰 На руках: <b>{money(user['balance'])}</b>",
        f"🏦 В банке: <b>{money(user['bank'])}</b>",
        f"🏪 Предприятий: <b>{sum(g['count'] for g in owned)}</b>",
    ]
    for g in owned:
        lines.append(f"   • {esc(g['name'])} ×{g['count']} — {money(g['per_hour'])}/час")
    lines.append(f"👑 VIP: {'Да' if user['vip'] else 'Нет'}")
    return "\n".join(lines)


@router.message(Command("me"))
async def cmd_me(m: Message, db):
    user, owned = await db.read(players.profile, m.from_user.id)
    await m.answer(render_profile(user, owned), reply_markup=main_kb())


@router.callback_query(F.data == "profile")
async def cb_profile(c: CallbackQuery, db):
    user, owned = await db.read(players.profile, c.from_user.id)
    await show(c, render_profile(user, owned), main_kb())
    await c.answer()
