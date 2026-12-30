"""Музей и коллекции."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from guro_bot_common import alert, fail, reply
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, gshort
import guro_game_museum as museum
import guro_game_players as players

router = Router()


def _kb(rows, back=("⬅️ Меню", "home")):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(1)
    return kb.as_markup()


@router.message(Command("museum"))
@router.callback_query(F.data == "museum")
async def museum_home(event, db):
    parts = (getattr(event, "text", "") or "").split()[1:] if isinstance(event, Message) else []
    uid = int(parts[0]) if parts and parts[0].isdigit() else event.from_user.id
    try:
        user, data = await db.read(lambda c, u: (players.require_user(c, u), museum.showcase(c, u)), uid)
    except GameError as e:
        await fail(event, str(e))
        return
    lines = [f"🏺 <b>Музей: {esc(clip(user['first_name'] or uid, 18))}</b>", f"Достижений: {data['achievements']} · собрано коллекций: {data['sets']}"]
    for title, rows in (("Трофеи и редкости", [f"{esc(r['name'])} × {r['amount']}" for r in data["items"]]),
                        ("Редкие автомобили", [f"{esc(r['name'])}" + (f" №{r['serial']}/{r['limit_total']}" if r["limit_total"] else "") for r in data["cars"]]),
                        ("Ограниченные объекты", [f"{esc(r['name'])} №{r['serial']}/{r['limit_total']}" for r in data["assets"]])):
        if rows:
            lines += [SEP, f"<b>{title}</b>"] + rows[:6]
    if not (data["items"] or data["cars"] or data["assets"]):
        lines.append("Пока пусто: редкие предметы, машины и объекты появятся здесь.")
    own = uid == event.from_user.id
    lines.append("Чужой музей: /museum ID")
    await reply(event, "\n".join(lines), _kb([("🧩 Мои коллекции", "mset")] if own else []), image="museum")


@router.callback_query(F.data == "mset")
async def cb_sets(c: CallbackQuery, db):
    items = await db.read(museum.sets_status, c.from_user.id)
    lines = ["🧩 <b>Коллекции</b>", "Собери набор и получи награду — один раз."]
    rows = []
    for s in items:
        state = "✅ получено" if s["claimed"] else f"{s['have']}/{s['need']}"
        lines.append(f"<b>{esc(s['name'])}</b> — {state} · {gshort(s['money'])} + {s['credits']} кр.")
        if s["ready"]:
            rows.append((f"🎁 Забрать: {s['name']}", f"msetc:{s['id']}"))
    await reply(c, "\n".join(lines), _kb(rows, back=("⬅️ Музей", "museum")), image="museum")


@router.callback_query(F.data.startswith("msetc:"))
async def cb_claim(c: CallbackQuery, db):
    try:
        item = await db.tx(museum.claim_set, c.from_user.id, c.data.split(":", 1)[1])
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Коллекция «{item['name']}»: награда получена")
    await cb_sets(c, db)
