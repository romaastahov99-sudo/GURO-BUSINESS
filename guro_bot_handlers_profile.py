from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from guro_bot_common import fail, reply
from guro_bot_keyboards import back_kb, main_kb
import guro_game_vip as vip
from guro_errors import GameError
from guro_fmt import SEP, bar, clip, esc, fmt_date, gshort, short
import guro_game_players as players

router = Router()


def _name(user) -> str:
    return clip(user["first_name"] or user["username"] or "Игрок")


def render_profile(p) -> str:
    u, st = p["user"], p["stats"]
    cur, nxt, frac = p["progress"]
    per_hour = sum(g["per_hour"] for g in p["owned"])
    lines = [
        f"👤 <b>{esc(_name(u))}</b>",
        f"🎖 {esc(p['title'])} · ⭐ Уровень <b>{u['level']}</b>",
        f"{bar(frac)} {int(frac * 100)}%  ({short(u['xp'])}/{short(nxt)} XP)",
        SEP,
        f"🏪 Бизнесы: <b>{sum(g['count'] for g in p['owned'])} шт.</b>",
        f"📈 Доход: <b>+{gshort(per_hour)}/час</b>",
    ]
    for g in p["owned"]:
        lines.append(f"   • {esc(g['name'])} ×{g['count']} — {gshort(g['per_hour'])}/час")
    lines += [
        SEP,
        f"💰 Наличные: <b>{gshort(u['balance'])}</b>",
        f"🏦 Счёт: <b>{gshort(u['bank'])}</b>",
        f"🏢 Имущество: <b>{gshort(p['assets'])}</b>",
        f"💎 Состояние: <b>{gshort(p['net_worth'])}</b>  ·  🏆 №{p['rank_money']}",
        SEP,
        f"⛏ Добыто: <b>{short(st.get('mined_total', 0))}</b> · 💵 Собрано: <b>{gshort(st.get('income_collected', 0))}</b>",
        f"🏙 {esc(u['city'])} · 👑 VIP: {vip.name(u['vip'])} · с {fmt_date(u['created_at'])}",
        f"🆔 <code>{u['user_id']}</code> · 💎 кредитов: {u['credits']}",
    ]
    return "\n".join(lines)


def render_public(p) -> str:
    u, st = p["user"], p["stats"]
    return "\n".join([
        f"👤 <b>{esc(_name(u))}</b>",
        f"🎖 {esc(p['title'])} · ⭐ Уровень <b>{u['level']}</b>",
        SEP,
        f"💎 Состояние: <b>{gshort(p['net_worth'])}</b>  ·  🏆 №{p['rank_money']}",
        f"🏪 Бизнесов: <b>{sum(g['count'] for g in p['owned'])}</b> · ⛏ Добыто: <b>{short(st.get('mined_total', 0))}</b>",
        f"🏙 {esc(u['city'])} · 👑 VIP: {vip.name(u['vip'])}",
        f"📅 В игре с {fmt_date(u['created_at'])}",
    ])


@router.message(Command("me"))
@router.callback_query(F.data == "profile")
async def profile_screen(event, db):
    p = await db.read(players.profile, event.from_user.id)
    await reply(event, render_profile(p), main_kb(), image="profile")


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
    await reply(m, render_public(p), back_kb(), image="profile")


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
    await reply(c, render_public(p), back_kb([("🏆 К рейтингу", "top")]), image="profile")
