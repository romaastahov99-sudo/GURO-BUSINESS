import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_perms as perms
import guro_admin_service as service
from guro_bot_common import alert, fail, notify, reply
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, fmt_wait, gshort
import guro_game_events as events
import guro_game_hall as hall
import guro_game_news as news
from guro_game_data import EVENT_METRICS, NEWS_PAGE

router = Router()
KIND_ICON = {"event": "🎉", "record": "🏆", "car": "🚗", "admin": "📢", "economy": "📈"}
KIND_NAMES = {"all": "Все", "event": "События", "car": "Авто", "record": "Рекорды", "admin": "Объявления"}


def _kb(rows, back=("⬅️ Меню", "home"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


def _stamp(ts) -> str:
    return time.strftime("%d.%m %H:%M", time.localtime(ts))


async def _tick(db, bot) -> None:
    """Ленивое завершение событий + запись «первых» в зал славы; уведомления победителям."""
    notes = await db.tx(events.settle_due)
    await db.tx(hall.refresh)
    if notes:
        await notify(bot, notes)


# ---------- события ----------
@router.message(Command("events"))
@router.callback_query(F.data == "ev")
async def events_home(event, db):
    await _tick(db, event.bot)
    active = await db.read(events.active_events)
    past = await db.read(events.history, 3)
    now = int(time.time())
    rows = [(f"🟢 {clip(e['title'], 28)} · {fmt_wait(e['ends_at'] - now)}", f"evc:{e['id']}") for e in active]
    rows += [(f"🏁 {clip(e['title'], 28)}", f"evc:{e['id']}") for e in past]
    text = "🎉 <b>События GURO</b>\n" + (f"Идёт сейчас: {len(active)}. Участвуй и побеждай!" if active else "Сейчас активных событий нет. Загляни позже или в раздел новостей.")
    await reply(event, text, _kb(rows), image="events")


def _event_text(ev, table, me, rewards) -> str:
    now = int(time.time())
    state = {"active": f"🟢 идёт, осталось {fmt_wait(ev['ends_at'] - now)}" if ev["ends_at"] and ev["ends_at"] > now else "⏳ завершается",
             "finished": "🏁 завершено", "draft": "📝 подготовка", "cancelled": "❌ отменено"}[ev["status"]]
    lines = [f"🎉 <b>{esc(ev['title'])}</b>", state, f"Что считается: {esc(EVENT_METRICS[ev['metric']])} (только действия после вступления)"]
    if ev["scope"] == "corp":
        lines.append("👥 Соревнование корпораций: в зачёте корпорации, от которых участвуют минимум 2 человека. Приз — в казну.")
    if ev["description"]:
        lines.append(esc(ev["description"]))
    lines.append(SEP)
    lines.append("<b>Награды</b>")
    for rw in rewards:
        places = f"{rw['place_from']}" if rw["place_from"] == rw["place_to"] else f"{rw['place_from']}–{rw['place_to']}"
        what = {"credits": f"{rw['amount']} кредитов", "money": f"{gshort(rw['amount'])}", "item": f"{rw['amount']} × {esc(rw['ref'])}", "car": f"🚗 {esc(rw['ref'])}"}[rw["kind"]]
        lines.append(f"{places} место: {what}")
    lines += [SEP, "<b>Таблица</b>"]
    for i, r in enumerate(table, 1):
        lines.append(f"{i}. {esc(clip(r['first_name'] or r['user_id'], 16))} — {r['score']}")
    if not table:
        lines.append("Пока никого.")
    if me:
        lines.append(f"\nТвоё место: <b>{me[0]}</b> из {me[2]} · результат {me[1]}")
    return "\n".join(lines)


@router.callback_query(F.data.startswith("evc:"))
async def cb_event(c: CallbackQuery, db):
    await _show_event(c, db, int(c.data.split(":", 1)[1]))


async def _show_event(event, db, eid):
    await _tick(db, event.bot)
    ev = await db.read(events.get, eid)
    if ev is None:
        await fail(event, "Событие не найдено.")
        return
    table = await db.read(events.standings, eid, 10)
    me = await db.read(events.place_of, eid, event.from_user.id)
    rewards = await db.read(events.rewards_of, eid)
    rows = []
    if ev["status"] == "active" and me is None:
        rows.append(("✅ Участвовать", f"evj:{eid}"))
    rows.append(("🔄 Обновить", f"evc:{eid}"))
    await reply(event, _event_text(ev, table, me, rewards), _kb(rows, back=("⬅️ События", "ev")), image="events")


@router.callback_query(F.data.startswith("evj:"))
async def cb_join(c: CallbackQuery, db):
    eid = int(c.data.split(":", 1)[1])
    try:
        await db.tx(events.join, c.from_user.id, eid)
    except GameError as e:
        await alert(c, str(e))
        await _show_event(c, db, eid)
        return
    await c.answer("Ты в игре! Счёт идёт с этого момента.")
    await _show_event(c, db, eid)


# ---------- новости ----------
@router.message(Command("news"))
@router.callback_query(F.data == "news")
async def news_home(event, db):
    await _show_news(event, db, "all", 0)


async def _show_news(event, db, kind, page):
    rows, total = await db.read(news.latest, kind, page, NEWS_PAGE)
    sub = await db.read(lambda conn, u: conn.execute("SELECT notify_news FROM users WHERE user_id=?", (u,)).fetchone()[0], event.from_user.id)
    lines = [f"📰 <b>GURO NEWS</b> · {KIND_NAMES.get(kind, kind)} · {total}"]
    kb = InlineKeyboardBuilder()
    for n in rows:
        kb.button(text=f"{KIND_ICON.get(n['kind'], '•')} {clip(n['title'], 40)}", callback_data=f"newsc:{n['id']}")
    for k, label in KIND_NAMES.items():
        kb.button(text=("•" if k == kind else "") + label, callback_data=f"newsl:{k}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"newsl:{kind}:{page - 1}")
    if (page + 1) * NEWS_PAGE < total:
        kb.button(text="▶️", callback_data=f"newsl:{kind}:{page + 1}")
    kb.button(text="📊 Сводка за сутки", callback_data="newsd")
    kb.button(text="🔕 Отключить рассылку" if sub else "🔔 Включить рассылку", callback_data=f"newssub:{0 if sub else 1}")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(*([1] * len(rows)), 3, 2, 2, 1)
    if not rows:
        lines.append("Новостей пока нет.")
    lines.append("Рассылка важных новостей (события, рекорды, редкие машины) по желанию — кнопка ниже.")
    await reply(event, "\n".join(lines), kb.as_markup(), image="news")


@router.callback_query(F.data.startswith("newsl:"))
async def cb_news_list(c: CallbackQuery, db):
    _, kind, page = c.data.split(":")
    await _show_news(c, db, kind, int(page))


@router.callback_query(F.data.startswith("newsc:"))
async def cb_news_card(c: CallbackQuery, db):
    n = await db.read(news.get, int(c.data.split(":", 1)[1]))
    if n is None or not n["visible"]:
        await alert(c, "Новость не найдена")
        return
    await reply(c, f"{KIND_ICON.get(n['kind'], '•')} <b>{esc(n['title'])}</b>\n{_stamp(n['created_at'])}\n{SEP}\n{esc(n['body'])}",
                _kb([], back=("⬅️ Новости", "news")), image=n["image"] if n["image"] in ("events", "news", "hall", "auction", "cars") or (n["image"] or "").startswith("car_") else "news")


@router.callback_query(F.data == "newsd")
async def cb_digest(c: CallbackQuery, db):
    d = await db.read(news.digest)
    lines = ["📊 <b>Сводка GURO за 24 часа</b>", f"Новых игроков: {d['new_players']} · активных: {d['active']}",
             f"Продано лотов на аукционе: {d['sold_lots']} · продано машин на рынке: {d['car_sales']}",
             f"Идущих событий: {d['events_running']}"]
    if d["top_sale"]:
        lines.append(f"Самая дорогая продажа: {esc(d['top_sale'][0])} — {gshort(d['top_sale'][1])}")
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Новости", "news")), image="news")


@router.callback_query(F.data.startswith("newssub:"))
async def cb_sub(c: CallbackQuery, db):
    on = c.data.endswith(":1")
    await db.tx(news.set_subscription, c.from_user.id, on)
    await c.answer("Рассылка включена" if on else "Рассылка отключена")
    await _show_news(c, db, "all", 0)


# ---------- зал славы ----------
@router.message(Command("hall"))
@router.callback_query(F.data == "hall")
async def hall_home(event, db):
    await db.tx(hall.refresh)
    rows = await db.read(hall.records, "all", 6)
    kb = InlineKeyboardBuilder()
    kb.button(text="👑 Текущие лидеры", callback_data="halll")
    kb.button(text="📜 Исторические рекорды", callback_data="hallr:all")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    lines = ["🏛 <b>Зал славы GURO BUSINESS</b>", "Исторические записи не удаляются и не меняются.", SEP, "<b>Последние достижения</b>"]
    lines += [f"{_stamp(r['created_at'])} · {esc(clip(r['first_name'] or r['user_id'], 14))}: {esc(r['title'])}" for r in rows] or ["Пока пусто."]
    await reply(event, "\n".join(lines), kb.as_markup(), image="hall")


@router.callback_query(F.data == "halll")
async def cb_leaders(c: CallbackQuery, db):
    data = await db.read(hall.leaders)
    lines = ["👑 <b>Текущие лидеры</b>"]
    for title, row in data.items():
        lines.append(f"{title}: " + (f"<b>{esc(clip(row['first_name'] or row['user_id'], 16))}</b> — {gshort(row['v'])}" if row else "—"))
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Зал славы", "hall")), image="hall")


@router.callback_query(F.data.startswith("hallr:"))
async def cb_records(c: CallbackQuery, db):
    cat = c.data.split(":", 1)[1]
    rows = await db.read(hall.records, cat, 12)
    kb = InlineKeyboardBuilder()
    for key, name in hall.CATEGORIES.items():
        kb.button(text=("•" if key == cat else "") + name, callback_data=f"hallr:{key}")
    kb.button(text="⬅️ Зал славы", callback_data="hall")
    kb.adjust(1)
    lines = [f"📜 <b>Исторические рекорды</b> · {hall.CATEGORIES.get(cat, 'все')}"]
    lines += [f"{_stamp(r['created_at'])} · <b>{esc(clip(r['first_name'] or r['user_id'], 14))}</b>: {esc(r['title'])}" + (f"\n   {esc(r['description'])}" if r["description"] else "") for r in rows] or ["Записей нет."]
    await reply(c, "\n".join(lines)[:3800], kb.as_markup(), image="hall")


# ---------- админ: события и новости ----------
def _args(m: Message):
    return (m.text or "").split()[1:]


def _int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


async def _run(m, db, fn, *a):
    try:
        return await db.tx(fn, *a)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return None


@router.message(Command("eventnew", "corpeventnew"))
async def cmd_eventnew(m: Message, db):
    corp = (m.text or "").startswith("/corpeventnew")
    parts = [x.strip() for x in (m.text or "").partition(" ")[2].split("|")]
    hours = _int(parts[2]) if len(parts) >= 3 else None
    if len(parts) < 3 or hours is None:
        await m.answer("Формат: /eventnew Название|метрика|часы|описание\nМетрики: " + ", ".join(EVENT_METRICS))
        return
    eid = await _run(m, db, service.event_create, m.from_user.id, parts[0], parts[1], hours, parts[3] if len(parts) > 3 else "", corp)
    if eid:
        await m.answer(f"Событие #{eid} создано (черновик). Добавь награды: /eventreward {eid} 1-1 money 1000000\nЗапуск: /eventstart {eid}")


@router.message(Command("eventreward"))
async def cmd_eventreward(m: Message, db):
    p = _args(m)
    if len(p) < 4 or _int(p[0]) is None or "-" not in p[1] and not p[1].isdigit():
        await m.answer("Формат: /eventreward ID места(1-3 или 1) тип(money|credits|item|car) значение [кол-во]\nПримеры: /eventreward 1 1 car guro_royal_gt · /eventreward 1 2-5 item res_gold 10 · /eventreward 1 1-1 money 500000")
        return
    lo, _, hi = p[1].partition("-")
    place_from, place_to = _int(lo), _int(hi or lo)
    kind = p[2].lower()
    amount = _int(p[4]) if kind == "item" and len(p) > 4 else (_int(p[3]) if kind in ("money", "credits") else 1)
    ref = None if kind in ("money", "credits") else p[3]
    if place_from is None or place_to is None or amount is None:
        await m.answer("Некорректные числа.")
        return
    if await _run(m, db, service.event_reward, m.from_user.id, _int(p[0]), place_from, place_to, kind, ref, amount):
        await m.answer("Награда добавлена.")


@router.message(Command("eventstart"))
async def cmd_eventstart(m: Message, db):
    eid = _int((_args(m) or [None])[0])
    if eid is None:
        await m.answer("Формат: /eventstart ID")
        return
    if await _run(m, db, lambda conn, a, i: service.event_start(conn, a, i) or True, m.from_user.id, eid):
        await m.answer("Событие запущено, новость опубликована.")


async def _end(m, db, cancel):
    eid = _int((_args(m) or [None])[0])
    if eid is None:
        await m.answer(f"Формат: /{'eventcancel' if cancel else 'eventend'} ID")
        return
    notes = []
    try:
        winners = await db.tx(lambda conn, a, i, c, n: service.event_end(conn, a, i, c, n), m.from_user.id, eid, cancel, notes)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, notes)
    await m.answer("Событие отменено." if cancel else f"Событие завершено. Награждено игроков: {len(winners)}.")


@router.message(Command("eventend"))
async def cmd_eventend(m: Message, db):
    await _end(m, db, False)


@router.message(Command("eventcancel"))
async def cmd_eventcancel(m: Message, db):
    await _end(m, db, True)


@router.message(Command("eventlist"))
async def cmd_eventlist(m: Message, db):
    role = await db.read(lambda conn, u: perms.role_of(conn, u), m.from_user.id)
    if not perms.can(role, "event.edit"):
        await m.answer("⛔ Эта команда доступна только администрации.")
        return
    rows = await db.read(lambda conn: conn.execute("SELECT id,title,status,metric FROM events ORDER BY id DESC LIMIT 10").fetchall())
    await m.answer("🎉 События:\n" + ("\n".join(f"#{r['id']} {esc(r['title'])} · {r['status']} · {r['metric']}" for r in rows) or "нет"))


@router.message(Command("newspost"))
async def cmd_newspost(m: Message, db):
    title, _, body = (m.text or "").partition(" ")[2].partition("|")
    if not title.strip() or not body.strip():
        await m.answer("Формат: /newspost Заголовок|Текст")
        return
    if await _run(m, db, service.news_publish, m.from_user.id, title.strip(), body.strip()):
        await m.answer("Новость опубликована.")


@router.message(Command("newshide"))
async def cmd_newshide(m: Message, db):
    nid = _int((_args(m) or [None])[0])
    if nid is None:
        await m.answer("Формат: /newshide ID (запись остаётся в аудите)")
        return
    if await _run(m, db, lambda conn, a, i: service.news_hide(conn, a, i) or True, m.from_user.id, nid):
        await m.answer("Новость скрыта из ленты.")
