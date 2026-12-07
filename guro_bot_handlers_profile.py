from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from guro_bot_common import fail, reply
from guro_bot_keyboards import back_kb, main_kb
from guro_errors import GameError
from guro_fmt import bar, esc, fmt_date, money
import guro_game_players as players

router = Router()


def _name(user) -> str:
    return user["first_name"] or user["username"] or "Игрок"


def render_profile(p) -> str:
    u, st = p["user"], p["stats"]
    cur, nxt, frac = p["progress"]
    lines = [
        f"👤 <b>{esc(_name(u))}</b> · {esc(p['title'])}",
        f"🆔 <code>{u['user_id']}</code> · с {fmt_date(u['created_at'])}",
        f"🏙 Город: <b>{esc(u['city'])}</b>",
        f"⭐ Уровень <b>{u['level']}</b> · XP {u['xp']}",
        f"{bar(frac)} {int(frac * 100)}% до уровня {u['level'] + 1} ({u['xp']}/{nxt})",
        "",
        f"💰 На руках: <b>{money(u['balance'])}</b>",
        f"🏦 В банке: <b>{money(u['bank'])}</b>",
        f"🏢 Имущество: <b>{money(p['assets'])}</b>",
        f"💎 Состояние: <b>{money(p['net_worth'])}</b>",
        f"🏆 Место по богатству: <b>№{p['rank_money']}</b>",
        "",
        f"🏪 Предприятий: <b>{sum(g['count'] for g in p['owned'])}</b>",
    ]
    for g in p["owned"]:
        lines.append(f"   • {esc(g['name'])} ×{g['count']} — {money(g['per_hour'])}/час")
    lines += [
        "",
        f"⛏ Добыто ресурсов: <b>{st.get('mined_total', 0)}</b>",
        f"💵 Собрано дохода: <b>{money(st.get('income_collected', 0))}</b>",
        f"👑 VIP: {'Да' if u['vip'] else 'Нет'}",
    ]
    return "\n".join(lines)


def render_public(p) -> str:
    u, st = p["user"], p["stats"]
    return "\n".join([
        f"👤 <b>{esc(_name(u))}</b> · {esc(p['title'])}",
        f"⭐ Уровень {u['level']} · 🏙 {esc(u['city'])}",
        f"💎 Состояние: {money(p['net_worth'])} (№{p['rank_money']} по богатству)",
        f"🏪 Предприятий: {sum(g['count'] for g in p['owned'])}",
        f"⛏ Добыто ресурсов: {st.get('mined_total', 0)}",
        f"📅 В игре с {fmt_date(u['created_at'])}",
        f"👑 VIP: {'Да' if u['vip'] else 'Нет'}",
    ])


@router.message(Command("me"))
@router.callback_query(F.data == "profile")
async def profile_screen(event, db):
    p = await db.read(players.profile, event.from_user.id)
    await reply(event, render_profile(p), main_kb())


@router.message(Command("profile"))
async def cmd_profile(m: Message, command: CommandObject, db):
    arg = (command.args or "").strip()
    if not arg.isdigit():
        await m.answer("Формат: /profile ID — профиль другого игрока. Свой профиль: /me")
        return
    try:
        p = await db.read(players.profile, int(arg))
    except GameError:
        await m.answer("Игрок не найден.")
        return
    await m.answer(render_public(p))


@router.callback_query(F.data.startswith("pub:"))
async def cb_public(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if not raw.isdigit():
        await fail(c, "Некорректный игрок")
        return
    try:
        p = await db.read(players.profile, int(raw))
    except GameError:
        await fail(c, "Игрок не найден")
        return
    await reply(c, render_public(p), back_kb([("🏆 К рейтингу", "top")]))
