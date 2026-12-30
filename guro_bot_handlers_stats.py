from aiogram import F, Router
from aiogram.filters import Command

from guro_bot_common import reply
from guro_bot_keyboards import back_kb, top_kb
from guro_fmt import esc, money
import guro_game_stats as stats
import guro_game_settings as settings

router = Router()

HELP = (
    "❓ <b>Помощь GURO BUSINESS</b>\n"
    "Все команды — в кнопке «Меню» рядом с полем ввода.\n\n"
    "👤 /me · /profile ID · /rep · /ach · /tasks · /season\n"
    "⛏ /mine · /sell · /inventory · /business · /assets · /sellgoods\n"
    "💰 /bank · /daily · /pay · /send · /transfers\n"
    "🔨 /auction · /aucnew · /bid · /lot · /market · /deals\n"
    "🚗 /cars · /travel · /city · /contracts · /energy\n"
    "💎 /credits · /vipshop · /cases · /corp\n🏠 /estate · /grid · /museum\n"
    "📰 /events · /news · /hall · /top · /world · /path\n\n"
    "⛏ Шахта: раз в {cooldown} секунд.\n"
    "🏪 Бизнес: доход копится каждый час, максимум 24 часа.\n"
    "⭐ Опыт дают добыча, покупки, доход, продажа и бонус."
)


def render_top(kind: str, rows) -> str:
    label = stats.KINDS[kind][0]
    lines = [f"🏆 <b>Топ-10: {label}</b>"]
    for i, r in enumerate(rows, 1):
        name = r["first_name"] or r["username"] or "Игрок"
        value = money(r["value"]) if kind == "money" else f"{r['value']}"
        suffix = " XP" if kind == "level" else ""
        lines.append(f"{i}. {esc(name)} · ур. {r['level']} · {value}{suffix}")
    lines.append("\nНажми номер, чтобы открыть профиль игрока.")
    return "\n".join(lines)


def render_world(w) -> str:
    return (f"📊 <b>Статистика мира</b>\nИгроков: {w['players']}\n"
            f"Предприятий: {w['businesses']}\nДенег в экономике: {money(w['money'])}")


@router.message(Command("top"))
@router.callback_query(F.data == "top")
async def top_screen(event, db):
    await _top(event, db, "money")


@router.callback_query(F.data.startswith("top:"))
async def top_kind(c, db):
    kind = c.data.split(":", 1)[1]
    await _top(c, db, kind if kind in stats.KINDS else "money")


async def _top(event, db, kind):
    rows = await db.read(stats.top, kind, 10)
    await reply(event, render_top(kind, rows), top_kb(kind, [r["user_id"] for r in rows]), image="top")


@router.message(Command("world"))
@router.callback_query(F.data == "world")
async def world_screen(event, db):
    await reply(event, render_world(await db.read(stats.world)), back_kb(), image="main")


@router.message(Command("help"))
@router.callback_query(F.data == "help")
async def help_screen(event, db):
    cooldown = await db.read(settings.get, "mine_cooldown")
    await reply(event, HELP.replace("{cooldown}", str(cooldown)), back_kb(), image="main")
