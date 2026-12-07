from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from guro_bot_common import show
from guro_bot_keyboards import back_kb
from guro_fmt import esc, money
import guro_game_stats as stats

router = Router()

HELP = (
    "❓ <b>Помощь GURO BUSINESS</b>\n"
    "/start — начать игру\n/menu — главное меню\n/me — профиль\n/myid — твой ID\n"
    "/mine — добыча\n/daily — бонус\n/top — топ игроков\n/world — статистика мира\n\n"
    "⛏ Шахта: добывай ресурсы раз в 45 секунд.\n"
    "📦 Продажа: продаёт всю добытую руду.\n"
    "🏪 Бизнес: покупай предприятия; доход копится каждый час, максимум 24 часа за один сбор.\n"
    "🏦 Банк: переводи деньги между наличными и счётом.\n"
    "🎁 Ежедневный бонус: забирай награду раз в день."
)


def render_top(rows) -> str:
    lines = ["🏆 <b>Топ-10 игроков по наличным</b>"]
    for i, r in enumerate(rows, 1):
        name = r["first_name"] or r["username"] or "Игрок"
        lines.append(f"{i}. {esc(name)} · ур. {r['level']} · {money(r['balance'])}")
    return "\n".join(lines)


def render_world(w) -> str:
    return (f"📊 <b>Статистика мира</b>\nИгроков: {w['players']}\n"
            f"Предприятий: {w['businesses']}\nДенег в экономике: {money(w['money'])}")


@router.callback_query(F.data == "top")
async def cb_top(c: CallbackQuery, db):
    await show(c, render_top(await db.read(stats.top_by_balance)), back_kb())
    await c.answer()


@router.callback_query(F.data == "world")
async def cb_world(c: CallbackQuery, db):
    await show(c, render_world(await db.read(stats.world)), back_kb())
    await c.answer()


@router.callback_query(F.data == "help")
async def cb_help(c: CallbackQuery):
    await show(c, HELP, back_kb())
    await c.answer()


@router.message(Command("top"))
async def cmd_top(m: Message, db):
    await m.answer(render_top(await db.read(stats.top_by_balance)))


@router.message(Command("world"))
async def cmd_world(m: Message, db):
    await m.answer(render_world(await db.read(stats.world)))
