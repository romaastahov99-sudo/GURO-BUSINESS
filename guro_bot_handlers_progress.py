"""Достижения, ежедневные и еженедельные задания, сезоны."""
import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_service as service
from guro_bot_common import alert, notify, reply
from guro_errors import GameError
from guro_fmt import SEP, bar, clip, esc, gshort
import guro_game_achievements as achievements
import guro_game_seasons as seasons

router = Router()


def _kb(rows, back=("⬅️ Меню", "home")):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(1)
    return kb.as_markup()


def _categories():
    out = []
    for a in achievements.catalog_list():
        if a[1] not in out:
            out.append(a[1])
    return out


def _reward(money, cr) -> str:
    return gshort(money) + (f" + {cr} кр." if cr else "")


@router.message(Command("ach"))
@router.callback_query(F.data == "ach")
async def ach_home(event, db):
    uid = event.from_user.id
    new = await db.tx(achievements.check, uid)
    have = await db.read(achievements.earned, uid)
    total = achievements.catalog_list()
    lines = [f"🏅 <b>Достижения</b>: {len(have)}/{len(total)}", bar(len(have) / len(total), 12)]
    if new:
        lines += [SEP, "<b>Новые!</b>"] + [f"{a[2]} {esc(a[3])} — {_reward(a[8], a[9])}" for a in new[:8]]
        if len(new) > 8:
            lines.append(f"…и ещё {len(new) - 8}")
    rows = []
    for i, cat in enumerate(_categories()):
        items = [a for a in total if a[1] == cat]
        rows.append((f"{items[0][2]} {cat} · {sum(1 for a in items if a[0] in have)}/{len(items)}", f"achc:{i}"))
    await reply(event, "\n".join(lines), _kb(rows), image="ach")


@router.callback_query(F.data.startswith("achc:"))
async def cb_category(c: CallbackQuery, db):
    cats = _categories()
    i = int(c.data.split(":", 1)[1])
    if not 0 <= i < len(cats):
        await alert(c, "Нет такой категории")
        return
    have, data = await db.read(lambda conn, u: (achievements.earned(conn, u), achievements.metrics(conn, u)), c.from_user.id)
    lines = [f"🏅 <b>{esc(cats[i])}</b>"]
    for aid, cat, icon, name, desc, metric, need, rarity, money, cr in achievements.catalog_list():
        if cat != cats[i]:
            continue
        mark = "✅" if aid in have else "▫️"
        prog = "" if aid in have else f" · {min(data.get(metric, 0), need)}/{need}"
        lines.append(f"{mark} <b>{esc(name)}</b> ({rarity.lower()}): {esc(desc)}{prog}")
    await reply(c, "\n".join(lines)[:3900], _kb([], back=("⬅️ Достижения", "ach")), image="ach")


@router.message(Command("tasks"))
@router.callback_query(F.data == "tasks")
async def tasks_home(event, db):
    items = await db.read(achievements.tasks, event.from_user.id)
    lines = ["📋 <b>Задания</b>"]
    rows = []
    for kind, title in (("daily", "Сегодня"), ("weekly", "На этой неделе")):
        lines += [SEP, f"<b>{title}</b>"]
        for t in [x for x in items if x["kind"] == kind]:
            state = "✅ получено" if t["claimed"] else ("🎁 готово" if t["ready"] else f"{t['progress']}/{t['goal']}")
            lines.append(f"{esc(t['name'])} — {state} · {_reward(t['money'], t['credits'])}")
            if t["ready"]:
                rows.append((f"🎁 {t['name']}", f"taskc:{t['id']}"))
    await reply(event, "\n".join(lines), _kb(rows), image="tasks")


@router.callback_query(F.data.startswith("taskc:"))
async def cb_task(c: CallbackQuery, db):
    try:
        item = await db.tx(achievements.claim_task, c.from_user.id, c.data.split(":", 1)[1])
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Получено: {_reward(item['money'], item['credits'])}")
    await tasks_home(c, db)


@router.message(Command("season"))
@router.callback_query(F.data == "season")
async def season_home(event, db):
    notes = await db.tx(seasons.settle_due)
    if notes:
        await notify(event.bot, notes)
    uid = event.from_user.id

    def work(conn, u):
        s = seasons.current(conn)
        return s, (seasons.standings(conn, s["id"], 10) if s else []), (seasons.my_score(conn, s["id"], u) if s else None), seasons.past(conn, 4)
    s, top, mine, old = await db.read(work, uid)
    rows = [(f"🏁 {clip(p['name'], 30)}", f"seasonr:{p['id']}") for p in old]
    if s is None:
        await reply(event, "🍂 <b>Сезоны GURO</b>\nСейчас сезон не идёт. Когда администрация запустит новый, появится таблица.", _kb(rows), image="season")
        return
    left = max(0, s["ends_at"] - int(time.time()))
    lines = [f"🍂 <b>Сезон «{esc(s['name'])}»</b>", f"До конца: {left // 86400} дн. {left % 86400 // 3600} ч",
             "Очки: шахта 2 · сделка 50 · контракт 40 · событие 100 · производство 10 · поездка 20 · бонус 30",
             "Призы: 1 место 5 млн + 500 кр., 2 — 3 млн + 300, 3 — 2 млн + 200, 4–10 — 500 тыс. + 50. Топ-3 получают кубок.", SEP]
    lines += [f"{i}. {esc(clip(r['first_name'] or r['user_id'], 16))} — {r['score']}" for i, r in enumerate(top, 1)] or ["Пока нет очков."]
    if mine:
        lines.append(f"\nТвоё место: <b>{mine[0]}</b> · очки {mine[1]}")
    await reply(event, "\n".join(lines), _kb([("🔄 Обновить", "season")] + rows), image="season")


@router.callback_query(F.data.startswith("seasonr:"))
async def cb_result(c: CallbackQuery, db):
    sid = int(c.data.split(":", 1)[1])
    s = await db.read(seasons.get, sid)
    if s is None:
        await alert(c, "Сезон не найден")
        return
    top = await db.read(seasons.standings, sid, 10)
    lines = [f"🏁 <b>Итоги сезона «{esc(s['name'])}»</b>"] + [f"{r['place']}. {esc(clip(r['first_name'] or r['user_id'], 16))} — {r['score']}" for r in top]
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Сезон", "season")), image="season")


@router.message(Command("seasonnew"))
async def cmd_seasonnew(m: Message, db):
    name, _, days = (m.text or "").partition(" ")[2].partition("|")
    if not name.strip() or not days.strip().isdigit():
        await m.answer("Формат: /seasonnew Название|дней")
        return
    try:
        sid = await db.tx(service.season_start, m.from_user.id, name, int(days))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"Сезон #{sid} запущен.")


@router.message(Command("seasonend"))
async def cmd_seasonend(m: Message, db):
    notes = []
    try:
        n = await db.tx(service.season_finish, m.from_user.id, notes)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, notes)
    await m.answer(f"Сезон завершён, участников в зачёте: {n}.")
