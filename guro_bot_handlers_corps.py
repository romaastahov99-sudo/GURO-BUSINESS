import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_service as service
from guro_bot_common import alert, notify, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, bar, clip, esc, gshort, money, parse_amount
import guro_game_corps as corps
from guro_game_data import BUSINESSES, CORP_CREATE_COST, CORP_DEPOSIT_STEPS, CORP_LOGOS, CORP_MAX_LEVEL, CORP_MIN_LEVEL, CORP_MIN_REP, CORP_ROLE_TITLES

router = Router()
IMG = "corp"
KINDS = {"treasury": "💰 Казна", "members": "👥 Участники", "level": "⭐ Уровень", "contrib": "🤝 Вклады", "business": "🏪 Предприятия"}
LOG_NAMES = {"create": "основана", "deposit": "вклад", "invite": "приглашение", "join": "вступление", "leave": "выход", "kick": "исключение", "role": "должность",
             "presidency": "президентство", "upgrade": "улучшение", "business_buy": "покупка предприятия", "business_sell": "продажа предприятия",
             "business_income": "доход предприятий", "quest": "задание", "championship": "чемпионат", "payout": "выплата", "disband": "роспуск", "event": "соревнование"}


def _kb(rows, back=("⬅️ Корпорация", "corp")):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(1)
    return kb.as_markup()


def _name(u) -> str:
    return clip((u["first_name"] or u["user_id"]) if u else "игрок", 16)


async def _tick(db, bot):
    notes = await db.tx(corps.settle_weekly)
    if notes:
        await notify(bot, notes)


async def _member(c, db):
    m = await db.read(corps.membership, c.from_user.id)
    if m is None:
        await alert(c, "Ты не в корпорации")
    return m


@router.message(Command("corp"))
@router.callback_query(F.data == "corp")
async def corp_home(event, db):
    await _tick(db, event.bot)
    uid = event.from_user.id
    m = await db.read(corps.membership, uid)
    if m is None:
        invites = await db.read(corps.invites_for, uid)
        text = (f"👥 <b>Корпорации GURO</b>\nТы пока без корпорации.\n{SEP}\nСоздать: уровень {CORP_MIN_LEVEL}+, репутация {CORP_MIN_REP}+, {money(CORP_CREATE_COST)}.\n"
                f"/corpnew Название|описание|логотип\nЛоготипы: {' '.join(CORP_LOGOS)}\nВступить: по приглашению или заявкой /corpjoin НОМЕР (номера в рейтинге).")
        rows = [("📩 Приглашения" + (f" ({len(invites)})" if invites else ""), "corpinv"), ("🏆 Рейтинг корпораций", "corpt:treasury")]
        await reply(event, text, _kb(rows, back=("⬅️ Меню", "home")), image=IMG)
        return
    c, rep, mem = await db.read(lambda conn, cid: (corps.get(conn, cid), corps.corp_reputation(conn, cid), corps.count(conn, cid)), m["corp_id"])
    lines = [f"{c['logo']} <b>{esc(c['name'])}</b> · уровень {c['level']}/{CORP_MAX_LEVEL}", esc(c["description"] or "—"), SEP,
             f"💰 Казна: <b>{gshort(c['treasury'])}</b>", f"👥 Участников: {mem}/{corps.cap(c['level'])}", f"🛡 Репутация корпорации: {rep}",
             f"Твоя должность: <b>{esc(CORP_ROLE_TITLES[m['role']])}</b> · твой вклад {gshort(m['contributed'])}"]
    rows = [("👥 Состав", "corpm"), ("💰 Внести в казну", "corpdep"), ("🏪 Предприятия корпорации", "corpb"), ("📋 Недельные задания", "corpq"),
            ("🏆 Рейтинг", "corpt:treasury"), ("📜 Журнал казны", "corplog")]
    if corps.rank(m["role"]) >= corps.rank("manager"):
        rows.append(("📨 Заявки на вступление", "corpr"))
    if corps.rank(m["role"]) >= corps.rank("director") and c["level"] < CORP_MAX_LEVEL:
        rows.append((f"⬆️ Улучшить ({gshort(corps.upgrade_cost(c['level']))})", "corpu"))
    rows.append(("⚠️ Распустить корпорацию", "corpdis") if m["role"] == "president" else ("🚪 Покинуть корпорацию", "corpleave"))
    await reply(event, "\n".join(lines), _kb(rows, back=("⬅️ Меню", "home")), image=IMG)


@router.callback_query(F.data == "corpm")
async def cb_members(c: CallbackQuery, db):
    m = await _member(c, db)
    if m is None:
        return
    rows = await db.read(corps.members, m["corp_id"])
    lines = [f"👥 <b>Состав</b> ({len(rows)})"] + [f"{CORP_ROLE_TITLES[r['role']]}: {esc(_name(r))} · вклад {gshort(r['contributed'])} (<code>{r['user_id']}</code>)" for r in rows[:25]]
    lines.append("\n/corpinvite ID · /corpkick ID · /corprole ID vice|director|manager|member · /corppresident ID")
    await reply(c, "\n".join(lines)[:3900], _kb([]), image=IMG)


@router.callback_query(F.data == "corpdep")
async def cb_deposit_screen(c: CallbackQuery, db):
    rows = [(f"💰 Внести {gshort(a)}", f"corpd:{a}") for a in CORP_DEPOSIT_STEPS]
    await reply(c, "💰 <b>Казна корпорации</b>\nВзносы нельзя забрать обратно: казна тратится на улучшения и предприятия. При роспуске остаток делится по вкладам.\nЛюбая сумма: /corpdeposit 50k",
                _kb(rows), image=IMG)


@router.callback_query(F.data.startswith("corpd:"))
async def cb_deposit(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    amount = int(raw) if raw.isdigit() else 0
    if amount not in CORP_DEPOSIT_STEPS:
        await alert(c, "Некорректная сумма")
        return
    try:
        total = await db.tx(corps.deposit, c.from_user.id, amount)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Внесено {gshort(amount)}. В казне {gshort(total)}")
    await corp_home(c, db)


@router.callback_query(F.data == "corplog")
async def cb_log(c: CallbackQuery, db):
    m = await _member(c, db)
    if m is None:
        return
    rows = await db.read(corps.log_page, m["corp_id"], 10)
    lines = ["📜 <b>Журнал корпорации</b>"]
    for r in rows:
        line = f"{time.strftime('%d.%m %H:%M', time.localtime(r['created_at']))} · {esc(_name(r))} · {LOG_NAMES.get(r['kind'], r['kind'])}"
        if r["amount"]:
            line += f" {'+' if r['amount'] > 0 else '-'}{gshort(abs(r['amount']))} → казна {gshort(r['treasury_after'])}"
        lines.append(line)
    await reply(c, "\n".join(lines), _kb([]), image=IMG)


@router.callback_query(F.data == "corpu")
async def cb_upgrade_confirm(c: CallbackQuery, db):
    m = await _member(c, db)
    if m is None:
        return
    await reply(c, f"⬆️ <b>Улучшить корпорацию?</b>\nУровень {m['corp_level']} → {m['corp_level'] + 1}: +5 мест и +2 предприятия.\nИз казны: {money(corps.upgrade_cost(m['corp_level']))}",
                confirm_kb("corpuok", "corp", "✅ Улучшить"), image=IMG)


@router.callback_query(F.data == "corpuok")
async def cb_upgrade(c: CallbackQuery, db):
    try:
        lvl = await db.tx(corps.upgrade, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Уровень {lvl}!")
    await corp_home(c, db)


@router.callback_query(F.data == "corpb")
async def cb_businesses(c: CallbackQuery, db):
    m = await _member(c, db)
    if m is None:
        return
    biz = await db.read(corps.businesses_of, m["corp_id"])
    lines = [f"🏪 <b>Предприятия корпорации</b> ({len(biz)}/{m['corp_level'] * 2})", "Доход идёт в казну; управляют директора и выше.", SEP]
    lines += [f"#{b['id']} {esc(b['name'])} — +{gshort(b['income'])}/ч · накоплено {gshort(b['pending'])}" for b in biz] or ["Пока нет."]
    rows = [("📥 Собрать доход в казну", "corpbc")] if biz else []
    rows += [(f"🛒 {n} · {gshort(s['price'])}", f"corpbb:{n}") for n, s in BUSINESSES.items()]
    rows += [(f"💱 Продать #{b['id']} {b['name']} (70%)", f"corpbs:{b['id']}") for b in biz[:4]]
    await reply(c, "\n".join(lines)[:3900], _kb(rows), image=IMG)


@router.callback_query(F.data.startswith("corpbb:"))
async def cb_buy_business(c: CallbackQuery, db):
    try:
        await db.tx(corps.buy_business, c.from_user.id, c.data.split(":", 1)[1])
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Куплено за счёт казны")
    await cb_businesses(c, db)


@router.callback_query(F.data == "corpbc")
async def cb_collect(c: CallbackQuery, db):
    try:
        total = await db.tx(corps.collect_businesses, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"В казну: {gshort(total)}")
    await cb_businesses(c, db)


@router.callback_query(F.data.startswith("corpbs:"))
async def cb_sell_business(c: CallbackQuery, db):
    try:
        refund = await db.tx(corps.sell_business, c.from_user.id, int(c.data.split(":", 1)[1]))
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Продано, в казну {gshort(refund)}")
    await cb_businesses(c, db)


@router.callback_query(F.data == "corpq")
async def cb_quests(c: CallbackQuery, db):
    m = await _member(c, db)
    if m is None:
        return
    items = await db.read(corps.quests_status, m["corp_id"])
    lines = ["📋 <b>Недельные задания</b>", "Действия участников с понедельника (со дня после вступления). Награду забирают директора и выше.", SEP]
    rows = []
    for q in items:
        state = "✅ получено" if q["claimed"] else ("🎁 можно забрать" if q["ready"] else f"{q['progress']}/{q['target']}")
        lines.append(f"<b>{esc(q['name'])}</b> — {state} · {gshort(q['reward'])}\n{bar(q['progress'] / q['target'], 10)}")
        if q["ready"]:
            rows.append((f"🎁 Забрать: {q['name']}", f"corpqc:{q['quest']}"))
    await reply(c, "\n".join(lines), _kb(rows), image=IMG)


@router.callback_query(F.data.startswith("corpqc:"))
async def cb_claim(c: CallbackQuery, db):
    try:
        reward = await db.tx(corps.claim_quest, c.from_user.id, c.data.split(":", 1)[1])
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"В казну: {gshort(reward)}")
    await cb_quests(c, db)


@router.message(Command("corptop"))
@router.callback_query(F.data.startswith("corpt:"))
async def cb_top(event, db):
    kind = event.data.split(":", 1)[1] if isinstance(event, CallbackQuery) else "treasury"
    kind = kind if kind in KINDS else "treasury"
    rows = await db.read(corps.ranking, kind, 10)
    _, board = await db.read(corps.weekly_board, 3)
    lines = [f"🏆 <b>Рейтинг корпораций: {KINDS[kind]}</b>"]
    for i, r in enumerate(rows, 1):
        value = gshort(r["value"]) if kind in ("treasury", "contrib") else (r["level"] if kind == "level" else r["value"])
        lines.append(f"{i}. {r['logo']} {esc(r['name'])} (#{r['id']}) · ур.{r['level']} · {r['members']} уч. · {value}")
    if not rows:
        lines.append("Корпораций пока нет.")
    if board:
        lines += [SEP, "<b>Чемпионат прошлой недели</b>"] + [f"{b['place']}. {esc(b['name'])} — {b['score']} очков" for b in board]
    kb = InlineKeyboardBuilder()
    for k, label in KINDS.items():
        kb.button(text=("•" if k == kind else "") + label, callback_data=f"corpt:{k}")
    kb.button(text="⬅️ Корпорация", callback_data="corp")
    kb.adjust(2, 2, 1, 1)
    await reply(event, "\n".join(lines) + "\nЗаявка на вступление: /corpjoin НОМЕР", kb.as_markup(), image=IMG)


@router.callback_query(F.data == "corpinv")
async def cb_invites(c: CallbackQuery, db):
    rows = await db.read(corps.invites_for, c.from_user.id)
    kb = InlineKeyboardBuilder()
    for i in rows:
        kb.button(text=f"✅ {i['logo']} {i['corp_name']}", callback_data=f"corpiy:{i['id']}")
        kb.button(text="✖️", callback_data=f"corpin:{i['id']}")
    kb.button(text="⬅️ Корпорация", callback_data="corp")
    kb.adjust(*([2] * len(rows)), 1)
    await reply(c, "📩 <b>Приглашения</b>\n" + ("Нет активных." if not rows else "Приглашение действует 3 дня."), kb.as_markup(), image=IMG)


@router.callback_query(F.data.startswith(("corpiy:", "corpin:")))
async def cb_invite_answer(c: CallbackQuery, db):
    op, _, raw = c.data.partition(":")
    try:
        cid = await db.tx(corps.respond_invite, c.from_user.id, int(raw), op == "corpiy")
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Ты в корпорации!" if cid else "Отклонено")
    await corp_home(c, db)


@router.callback_query(F.data == "corpr")
async def cb_requests(c: CallbackQuery, db):
    m = await db.read(corps.membership, c.from_user.id)
    if m is None or corps.rank(m["role"]) < corps.rank("manager"):
        await alert(c, "Нет доступа")
        return
    rows = await db.read(corps.requests_of, m["corp_id"])
    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(text=f"✅ {_name(r)}: {clip(r['text'] or 'без текста', 20)}", callback_data=f"corpry:{r['id']}")
        kb.button(text="✖️", callback_data=f"corprn:{r['id']}")
    kb.button(text="⬅️ Корпорация", callback_data="corp")
    kb.adjust(*([2] * len(rows)), 1)
    await reply(c, "📨 <b>Заявки на вступление</b>\n" + ("Нет заявок." if not rows else "Выбери действие."), kb.as_markup(), image=IMG)


@router.callback_query(F.data.startswith(("corpry:", "corprn:")))
async def cb_request_answer(c: CallbackQuery, db):
    op, _, raw = c.data.partition(":")
    try:
        uid = await db.tx(corps.respond_request, c.from_user.id, int(raw), op == "corpry")
    except GameError as e:
        await alert(c, str(e))
        return
    await notify(c.bot, [(uid, "✅ Твоя заявка в корпорацию принята!" if op == "corpry" else "Твоя заявка в корпорацию отклонена.")])
    await c.answer("Готово")
    await cb_requests(c, db)


@router.callback_query(F.data == "corpleave")
async def cb_leave_confirm(c: CallbackQuery):
    await reply(c, "🚪 <b>Покинуть корпорацию?</b>\nВзносы не возвращаются. Вступить в другую можно через сутки.", confirm_kb("corpleaveok", "corp", "✅ Выйти"), image=IMG)


@router.callback_query(F.data == "corpleaveok")
async def cb_leave(c: CallbackQuery, db):
    try:
        await db.tx(corps.leave, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Ты вышел из корпорации")
    await corp_home(c, db)


@router.callback_query(F.data == "corpdis")
async def cb_disband_confirm(c: CallbackQuery):
    await reply(c, "⚠️ <b>Распустить корпорацию?</b>\nКазна разделится между участниками по их вкладам. Предприятия нужно продать заранее. Действие необратимо.",
                confirm_kb("corpdisok", "corp", "✅ Распустить"), image=IMG)


@router.callback_query(F.data == "corpdisok")
async def cb_disband(c: CallbackQuery, db):
    try:
        paid = await db.tx(corps.disband, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Распущена, выплачено {gshort(paid)}")
    await corp_home(c, db)


# ---------- команды ----------
def _args(m: Message):
    return (m.text or "").split()[1:]


def _target(m: Message, p):
    reply_msg = getattr(m, "reply_to_message", None)
    if reply_msg is not None and getattr(reply_msg, "from_user", None) is not None:
        return reply_msg.from_user.id, p
    if p and p[0].isdigit():
        return int(p[0]), p[1:]
    return None, p


async def _do(m: Message, db, fn, *args):
    """Транзакция с ответом об ошибке. Возвращает (успех, результат)."""
    try:
        return True, await db.tx(fn, *args)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return False, None


@router.message(Command("corpnew"))
async def cmd_new(m: Message, db):
    parts = [x.strip() for x in (m.text or "").partition(" ")[2].split("|")]
    if not parts or not parts[0]:
        await m.answer(f"Формат: /corpnew Название|описание|логотип\nЛоготипы: {' '.join(CORP_LOGOS)}\nУсловия: уровень {CORP_MIN_LEVEL}+, репутация {CORP_MIN_REP}+, {money(CORP_CREATE_COST)}.")
        return
    ok, cid = await _do(m, db, corps.create, m.from_user.id, parts[0], parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 and parts[2] else "🏛")
    if ok:
        await m.answer(f"✅ Корпорация создана (№{cid}). Открой /corp.")


@router.message(Command("corpdeposit"))
async def cmd_deposit(m: Message, db):
    p = _args(m)
    amount = parse_amount(p[0]) if p else None
    if amount is None:
        await m.answer("Формат: /corpdeposit СУММА (например 50k)")
        return
    ok, total = await _do(m, db, corps.deposit, m.from_user.id, amount)
    if ok:
        await m.answer(f"✅ Внесено {money(amount)}. В казне {money(total)}.")


@router.message(Command("corpinvite"))
async def cmd_invite(m: Message, db):
    target, _ = _target(m, _args(m))
    if target is None:
        await m.answer("Формат: /corpinvite ID — или ответом на сообщение игрока")
        return
    ok, _r = await _do(m, db, corps.invite, m.from_user.id, target)
    if ok:
        mem = await db.read(corps.membership, m.from_user.id)
        await m.answer("✅ Приглашение отправлено.")
        await notify(m.bot, [(target, f"📩 Тебя приглашают в корпорацию «{esc(mem['corp_name'])}». Открой /corp → Приглашения (3 дня).")])


@router.message(Command("corpjoin"))
async def cmd_join(m: Message, db):
    p = _args(m)
    if not p or not p[0].isdigit():
        await m.answer("Формат: /corpjoin НОМЕР [сообщение] (номера в /corptop)")
        return
    ok, _r = await _do(m, db, corps.request_join, m.from_user.id, int(p[0]), " ".join(p[1:]))
    if ok:
        corp = await db.read(corps.get, int(p[0]))
        await m.answer("✅ Заявка отправлена.")
        await notify(m.bot, [(corp["president_id"], f"📨 Новая заявка в «{esc(corp['name'])}»: /corp → Заявки.")])


@router.message(Command("corpkick"))
async def cmd_kick(m: Message, db):
    target, _ = _target(m, _args(m))
    if target is None:
        await m.answer("Формат: /corpkick ID")
        return
    ok, _r = await _do(m, db, corps.kick, m.from_user.id, target)
    if ok:
        await m.answer("Игрок исключён.")
        await notify(m.bot, [(target, "Тебя исключили из корпорации.")])


@router.message(Command("corprole"))
async def cmd_role(m: Message, db):
    target, rest = _target(m, _args(m))
    if target is None or not rest:
        await m.answer("Формат: /corprole ID vice|director|manager|member")
        return
    ok, _r = await _do(m, db, corps.set_role, m.from_user.id, target, rest[0])
    if ok:
        await m.answer("Должность изменена.")


@router.message(Command("corppresident"))
async def cmd_president(m: Message, db):
    target, _ = _target(m, _args(m))
    if target is None:
        await m.answer("Формат: /corppresident ID — передать президентство")
        return
    ok, _r = await _do(m, db, corps.transfer_presidency, m.from_user.id, target)
    if ok:
        await m.answer("Президентство передано, ты теперь вице-президент.")


@router.message(Command("corpdesc"))
async def cmd_desc(m: Message, db):
    ok, _r = await _do(m, db, corps.set_description, m.from_user.id, " ".join(_args(m)))
    if ok:
        await m.answer("Описание обновлено.")


# ---------- админ ----------
@router.message(Command("acorpinfo"))
async def cmd_admin_info(m: Message, db):
    p = _args(m)
    if not p or not p[0].isdigit():
        await m.answer("Формат: /acorpinfo НОМЕР")
        return
    ok, res = await _do(m, db, service.corp_info, m.from_user.id, int(p[0]))
    if not ok:
        return
    c, mem, log = res
    lines = [f"{c['logo']} #{c['id']} {esc(c['name'])} · ур.{c['level']} · казна {money(c['treasury'])} · {c['status']}", f"Президент: {c['president_id']}"]
    lines += [f"{r['role']}: {esc(_name(r))} ({r['user_id']}) вклад {gshort(r['contributed'])}" for r in mem[:15]]
    lines += [SEP] + [f"{LOG_NAMES.get(r['kind'], r['kind'])} {r['amount']} · {esc(r['note'] or '')}" for r in log]
    await m.answer("\n".join(lines)[:3900])


@router.message(Command("acorpdisband"))
async def cmd_admin_disband(m: Message, db):
    p = _args(m)
    if len(p) < 2 or not p[0].isdigit():
        await m.answer("Формат: /acorpdisband НОМЕР причина (казна делится по вкладам)")
        return
    ok, paid = await _do(m, db, service.corp_disband_admin, m.from_user.id, int(p[0]), " ".join(p[1:]))
    if ok:
        await m.answer(f"Корпорация распущена, выплачено {money(paid)}.")
