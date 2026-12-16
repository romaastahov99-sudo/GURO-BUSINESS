import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_service as service
from guro_bot_common import alert, fail, notify, reply
from guro_errors import GameError
from guro_fmt import SEP, bar, clip, esc, gshort
import guro_game_players as players
import guro_game_reputation as reputation
from guro_game_data import REP_QUESTS, REP_STARS

router = Router()
REASONS = {"deal": "сделка", "review": "оценка после сделки", "path": "«Путь к уважению»", "admin": "решение администрации", "review_removed": "оценка удалена"}
STAR = "⭐"


def _kb(rows, back=("⬅️ Меню", "home"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


def _name(u) -> str:
    return clip((u["first_name"] or u["username"] or "Игрок") if u else "Игрок", 18)


async def _card_data(db, uid):
    def work(conn, u):
        return {"user": players.require_user(conn, u), "score": reputation.score(conn, u), "title": reputation.title(conn, u),
                "stats": reputation.stats(conn, u), "history": reputation.history(conn, u, 6), "pending": len(reputation.pending_reviews(conn, u))}
    return await db.read(work, uid)


@router.message(Command("rep"))
@router.callback_query(F.data == "rep")
async def rep_home(event, db):
    parts = (getattr(event, "text", "") or "").split()[1:] if isinstance(event, Message) else []
    if parts and parts[0].isdigit():
        try:
            d = await _card_data(db, int(parts[0]))
        except GameError:
            await event.answer("Игрок не найден.")
            return
        text = (f"🛡 <b>{esc(_name(d['user']))}</b>\nРепутация: <b>{d['score']}/100 — {reputation.level_name(d['score'])}</b>\nЗвание: {esc(d['title'])}\n"
                f"Сделок: {d['stats']['deals']} · оценок: {d['stats']['reviews']}" + (f" · средняя {STAR}{d['stats']['avg']}" if d["stats"]["reviews"] else ""))
        await reply(event, text, _kb([(f"⭐ Отзывы о нём", f"reps:{parts[0]}")], back=None), image="rep")
        return
    d = await _card_data(db, event.from_user.id)
    limits = reputation.describe(d["score"])
    lines = [f"🛡 <b>Репутация: {d['score']}/100</b>", f"{reputation.level_name(d['score'])} · звание: <b>{esc(d['title'])}</b>", f"{bar(d['score'] / 100, 12)}",
             f"Сделок: {d['stats']['deals']} · оценок получено: {d['stats']['reviews']}" + (f" · средняя {STAR}{d['stats']['avg']}" if d["stats"]["reviews"] else ""), SEP]
    lines += ["<b>Ограничения:</b> " + ("нет — полный доступ к торговле." if not limits else "")] + [f"• {esc(x)}" for x in limits]
    lines += [SEP, "<b>Последние изменения</b>"]
    for h in d["history"]:
        lines.append(f"{time.strftime('%d.%m', time.localtime(h['created_at']))} {'+' if h['delta'] > 0 else ''}{h['delta']} → {h['score_after']} · {esc(REASONS.get(h['reason'], h['reason']))}")
    if not d["history"]:
        lines.append("Пока изменений не было: старт 70.")
    rows = [(f"⭐ Оценить сделки ({d['pending']})", "repd"), ("🧭 Путь к уважению", "path"), ("💬 Мои отзывы", f"reps:{event.from_user.id}")]
    await reply(event, "\n".join(lines), _kb(rows), image="rep")


@router.callback_query(F.data.startswith("reps:"))
async def cb_reviews(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if not raw.isdigit():
        return
    await _reviews(c, db, int(raw))


@router.message(Command("reviews"))
async def cmd_reviews(m: Message, db):
    p = (m.text or "").split()[1:]
    await _reviews(m, db, int(p[0]) if p and p[0].isdigit() else m.from_user.id)


async def _reviews(event, db, uid):
    rows = await db.read(reputation.reviews_of, uid, 8)
    lines = [f"💬 <b>Отзывы</b> · игрок {uid}"] + [
        f"{STAR * r['stars']} {esc(clip(r['reviewer_name'] or r['reviewer_id'], 14))}" + (f": {esc(r['text'])}" if r["text"] else "") + f" (#{r['id']})" for r in rows] or ["Отзывов пока нет."]
    lines.append("Пожаловаться на полученную оценку: /repreport НОМЕР причина")
    await reply(event, "\n".join(lines), _kb([], back=("⬅️ Репутация", "rep")), image="rep")


# ---------- оценка сделок ----------
@router.message(Command("deals"))
@router.callback_query(F.data == "repd")
async def deals_screen(event, db):
    rows = await db.read(reputation.pending_reviews, event.from_user.id)
    uid = event.from_user.id
    items = [(f"#{d['id']} {d['kind']} · {gshort(d['amount'])} · {_name({'first_name': d['partner_name'], 'username': None})}", f"revw:{d['id']}") for d in rows]
    await reply(event, "⭐ <b>Сделки без вашей оценки</b>\n" + ("Все сделки оценены." if not rows else "Выберите сделку и поставьте оценку (14 дней на оценку).\nС текстом: /review НОМЕР ЗВЁЗДЫ текст"),
                _kb(items, back=("⬅️ Репутация", "rep")), image="rep")


@router.callback_query(F.data.startswith("revw:"))
async def cb_pick(c: CallbackQuery):
    did = c.data.split(":", 1)[1]
    rows = [(f"{STAR * n} — {'отлично' if n == 5 else 'хорошо' if n == 4 else 'нормально' if n == 3 else 'плохо' if n == 2 else 'ужасно'}", f"revs:{did}:{n}") for n in (5, 4, 3, 2, 1)]
    await reply(c, f"⭐ <b>Оцените сделку #{esc(did)}</b>\nОценка влияет на репутацию партнёра. Менять её нельзя.", _kb(rows, back=("⬅️ Сделки", "repd")), image="rep")


@router.callback_query(F.data.startswith("revs:"))
async def cb_stars(c: CallbackQuery, db):
    _, did, n = c.data.split(":")
    try:
        res = await db.tx(reputation.review, c.from_user.id, int(did), int(n))
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Оценка сохранена")
    await deals_screen(c, db)


@router.message(Command("review"))
async def cmd_review(m: Message, db):
    p = (m.text or "").split()[1:]
    if len(p) < 2 or not p[0].isdigit() or not p[1].isdigit():
        await m.answer("Формат: /review НОМЕР_СДЕЛКИ ЗВЁЗДЫ(1-5) [текст]")
        return
    try:
        res = await db.tx(reputation.review, m.from_user.id, int(p[0]), int(p[1]), " ".join(p[2:]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer("✅ Оценка сохранена.")


@router.message(Command("repreport"))
async def cmd_report(m: Message, db):
    p = (m.text or "").split()[1:]
    if len(p) < 2 or not p[0].isdigit():
        await m.answer("Формат: /repreport НОМЕР_ОЦЕНКИ причина")
        return
    try:
        await db.tx(reputation.report_review, m.from_user.id, int(p[0]), " ".join(p[1:]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer("Жалоба принята и передана администрации. Оценка не удаляется автоматически.")


@router.message(Command("repappeal"))
async def cmd_appeal(m: Message, db):
    text = " ".join((m.text or "").split()[1:])
    try:
        aid = await db.tx(reputation.appeal, m.from_user.id, text)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}\nФормат: /repappeal подробное описание")
        return
    await m.answer(f"Апелляция #{aid} отправлена администрации.")


# ---------- Путь к уважению ----------
@router.message(Command("path"))
@router.callback_query(F.data == "path")
async def path_screen(event, db):
    items = await db.tx(reputation.path_progress, event.from_user.id)
    lines = ["🧭 <b>Путь к уважению</b>", "Репутацию нельзя купить: только честные сделки и стабильная игра.", SEP]
    rows = []
    for q in items:
        status = "✅ можно забрать" if q["ready"] else (f"⏳ снова через {q['wait'] // 3600} ч" if q["wait"] else f"{q['progress']}/{q['goal']}")
        lines.append(f"<b>{esc(q['name'])}</b> (+{q['reward']}) — {status}\n   {esc(q['desc'])} · выполнено раз: {q['done']}")
        if q["ready"]:
            rows.append((f"🎁 Забрать: {q['name']} (+{q['reward']})", f"pathc:{q['quest']}"))
    await reply(event, "\n".join(lines), _kb(rows, back=("⬅️ Репутация", "rep")), image="rep")


@router.callback_query(F.data.startswith("pathc:"))
async def cb_claim(c: CallbackQuery, db):
    q = c.data.split(":", 1)[1]
    try:
        gain = await db.tx(reputation.path_claim, c.from_user.id, q)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Репутация +{gain}")
    await path_screen(c, db)


# ---------- админ ----------
def _args(m: Message):
    return (m.text or "").split()[1:]


@router.message(Command("repadjust"))
async def cmd_adjust(m: Message, db):
    p = _args(m)
    if len(p) < 3 or not p[0].isdigit() or not p[1].lstrip("+-").isdigit():
        await m.answer("Формат: /repadjust ID ИЗМЕНЕНИЕ причина (причина обязательна), например /repadjust 123 -10 подтверждённое мошенничество")
        return
    try:
        old, new = await db.tx(service.rep_adjust, m.from_user.id, int(p[0]), int(p[1]), " ".join(p[2:]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"Репутация игрока {p[0]}: {old} → {new}. Записано в журнал.")


@router.message(Command("repinfo"))
async def cmd_repinfo(m: Message, db):
    p = _args(m)
    if not p or not p[0].isdigit():
        await m.answer("Формат: /repinfo ID")
        return
    try:
        d = await db.tx(service.rep_info, m.from_user.id, int(p[0]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    lines = [f"🛡 Игрок {p[0]}: {d['score']} ({reputation.level_name(d['score'])}) · {esc(d['title'])}", f"Сделок {d['stats']['deals']} · оценок {d['stats']['reviews']} · средняя {d['stats']['avg']}", SEP, "<b>История</b>"]
    lines += [f"{time.strftime('%d.%m %H:%M', time.localtime(h['created_at']))} {h['delta']:+d} → {h['score_after']} · {esc(h['reason'])} {esc(h['ref'] or '')} {esc(h['actor'] or '')}" for h in d["history"]]
    lines += ["<b>Оценки</b>"] + [f"#{r['id']} {STAR * r['stars']} от {r['reviewer_id']}: {esc(r['text'])}" for r in d["reviews"]]
    await m.answer("\n".join(lines)[:3900])


@router.message(Command("revdel"))
async def cmd_revdel(m: Message, db):
    p = _args(m)
    if len(p) < 2 or not p[0].isdigit():
        await m.answer("Формат: /revdel НОМЕР_ОЦЕНКИ причина")
        return
    try:
        target = await db.tx(service.rep_review_remove, m.from_user.id, int(p[0]), " ".join(p[1:]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"Оценка удалена из публичных, баллы игрока {target} скорректированы отдельной записью.")


@router.message(Command("appeals"))
async def cmd_appeals(m: Message, db):
    try:
        appeals, reports = await db.tx(service.rep_queue, m.from_user.id)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    lines = ["📨 <b>Апелляции</b>"] + [f"#{a['id']} игрок {a['user_id']}: {esc(clip(a['text'], 120))}" for a in appeals] or ["нет"]
    lines += [SEP, "<b>Жалобы на оценки</b>"] + [f"жалоба #{r['id']}: оценка #{r['review_id']} ({STAR * r['stars']}) на игрока {r['target_id']} от {r['reviewer_id']} — {esc(clip(r['reason'], 100))}" for r in reports] or ["нет"]
    lines.append("\nРешить: /appealdo НОМЕР accept|reject ИЗМЕНЕНИЕ комментарий · удалить оценку: /revdel")
    await m.answer("\n".join(lines)[:3900])


@router.message(Command("appealdo"))
async def cmd_appealdo(m: Message, db):
    p = _args(m)
    if len(p) < 3 or not p[0].isdigit() or p[1] not in ("accept", "reject"):
        await m.answer("Формат: /appealdo НОМЕР accept|reject [ИЗМЕНЕНИЕ] комментарий")
        return
    delta = int(p[2]) if p[2].lstrip("+-").isdigit() else 0
    note = " ".join(p[3:] if p[2].lstrip("+-").isdigit() else p[2:]) or "—"
    try:
        a = await db.tx(service.appeal_resolve, m.from_user.id, int(p[0]), p[1] == "accept", delta, note)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, [(a["user_id"], f"📨 Ваша апелляция #{a['id']} рассмотрена: {'принята' if p[1] == 'accept' else 'отклонена'}. {note}")])
    await m.answer("Решение записано.")
