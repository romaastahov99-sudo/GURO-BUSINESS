"""Кредиты, сертификаты, VIP и кейсы."""
import asyncio
import time
import uuid

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_service as service
import guro_bot_media as media
from guro_bot_common import alert, notify, render, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, gshort, money
import guro_game_cases as cases
import guro_game_catalog as catalog
import guro_game_credits as credits
import guro_game_inventory as inventory
import guro_game_players as players
import guro_game_vip as vip
from guro_game_data import CASES, CERTIFICATES, VIP_LEVELS

router = Router()
OPEN_DELAY = 1.0
REASONS = {"exchange": "обмен сертификата", "vip_buy": "покупка VIP", "vip_compensation": "компенсация за VIP", "case_buy": "покупка кейса",
           "case_reward": "награда из кейса", "contract": "контракт города", "event_reward": "награда события", "admin": "администрация"}


def _kb(rows, back=("⬅️ Меню", "home")):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(1)
    return kb.as_markup()


def _amount(n) -> str:
    return f"{n:,}".replace(",", " ")


# ---------- кредиты и сертификаты ----------
@router.message(Command("credits"))
@router.callback_query(F.data == "cred")
async def credits_home(event, db):
    uid = event.from_user.id

    def work(c, u):
        return credits.balance(c, u), credits.certificates_of(c, u), credits.history(c, u, 6), vip.level_of(c, u)
    bal, certs, hist, level = await db.read(work, uid)
    lines = [f"💎 <b>Кредиты: {_amount(bal)}</b>", f"👑 VIP: {vip.name(level)}", SEP, "<b>Сертификаты</b>"]
    rows = []
    for cid, title, value, have in certs:
        lines.append(f"{title}: {have} шт. · 1 = {value} кр.")
        if have:
            rows.append((f"🔄 Обменять {title.split()[0].lower()} ×1 (+{value})", f"certx:{cid}:1"))
            if have > 1:
                rows.append((f"🔄 Все {title.split()[0].lower()} ×{have} (+{value * have})", f"certx:{cid}:all"))
    lines += [SEP, "<b>История</b>"]
    lines += [f"{time.strftime('%d.%m', time.localtime(h['created_at']))} {h['delta']:+d} → {h['balance_after']} · {REASONS.get(h['reason'].split(':')[0], h['reason'])}" for h in hist] or ["Пока пусто."]
    lines.append("Сертификаты находятся в шахте, в кейсах и событиях; кредиты дают контракты и события.")
    rows += [("👑 VIP-статусы", "vip"), ("🎁 Кейсы", "cases")]
    await reply(event, "\n".join(lines), _kb(rows), image="credits")


@router.callback_query(F.data.startswith("certx:"))
async def cb_exchange(c: CallbackQuery, db):
    _, cid, qty = c.data.split(":")
    try:
        def work(conn, u):
            n = inventory.amount_of(conn, u, cid) if qty == "all" else int(qty)
            return credits.exchange(conn, u, cid, n)
        got = await db.tx(work, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"+{got} кредитов")
    await credits_home(c, db)


# ---------- VIP ----------
def _perk_line(level) -> str:
    p = vip.perks(level)
    return f"+{p['slots']} мест предприятий · +{p['income']}% дохода · +{p['mine']}% добычи · +{p['daily']}% бонуса · +{p['production']}% скорости производства"


@router.message(Command("vipshop"))
@router.callback_query(F.data == "vip")
async def vip_home(event, db):
    uid = event.from_user.id
    level, bal = await db.read(lambda c, u: (vip.level_of(c, u), credits.balance(c, u)), uid)
    lines = [f"👑 <b>VIP-статусы</b> · твой: <b>{vip.name(level)}</b> · кредитов: {_amount(bal)}", SEP]
    rows = []
    for lv, spec in VIP_LEVELS.items():
        price = "только из редких кейсов" if spec[1] is None else f"{spec[1]} кр."
        lines.append(f"<b>{lv}. {spec[0]}</b> ({price})\n{_perk_line(lv)}")
        if spec[1] is not None and lv > level:
            rows.append((f"Купить {spec[0]} · {vip.upgrade_price(level, lv)} кр.", f"vipb:{lv}"))
    lines.append("\nУровень один, бонусы не складываются. Повышение — с доплатой разницы. Передать другому: /vipgift (ответом на сообщение).")
    rows.append(("💎 Кредиты", "cred"))
    await reply(event, "\n".join(lines), _kb(rows), image="vip")


@router.callback_query(F.data.startswith("vipb:"))
async def cb_vip_confirm(c: CallbackQuery, db):
    lv = int(c.data.split(":", 1)[1])
    if lv not in VIP_LEVELS or VIP_LEVELS[lv][1] is None:
        await alert(c, "Этот VIP не продаётся")
        return
    current = await db.read(vip.level_of, c.from_user.id)
    if current >= lv:
        await alert(c, "У тебя уже этот или более высокий VIP")
        return
    await reply(c, f"👑 <b>{VIP_LEVELS[lv][0]} VIP</b>\n{_perk_line(lv)}\nЦена: {vip.upgrade_price(current, lv)} кредитов", confirm_kb(f"vipok:{lv}", "vip", "✅ Купить"), image="vip")


@router.callback_query(F.data.startswith("vipok:"))
async def cb_vip_buy(c: CallbackQuery, db):
    try:
        await db.tx(vip.buy, c.from_user.id, int(c.data.split(":", 1)[1]))
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("VIP активирован!")
    await vip_home(c, db)


@router.message(Command("vipgift"))
async def cmd_vipgift(m: Message, db):
    p = (m.text or "").split()[1:]
    r = getattr(m, "reply_to_message", None)
    target = r.from_user.id if r is not None and getattr(r, "from_user", None) else (int(p[0]) if p and p[0].isdigit() else None)
    if target is None:
        await m.answer("Ответь /vipgift на сообщение игрока или напиши /vipgift ID")
        return
    level = await db.read(vip.level_of, m.from_user.id)
    if not level:
        await m.answer("У тебя нет VIP.")
        return
    user = await db.read(players.get_user, target)
    if user is None:
        await m.answer("Получатель не зарегистрирован.")
        return
    await m.answer(f"🎁 Передать <b>{vip.name(level)} VIP</b> игроку {esc(clip(user['first_name'] or target, 18))}? Ты потеряешь свой статус.",
                   reply_markup=confirm_kb(f"vipg:{target}", "vip", "✅ Передать"))


@router.callback_query(F.data.startswith("vipg:"))
async def cb_vipgift(c: CallbackQuery, db):
    target = int(c.data.split(":", 1)[1])
    try:
        level = await db.tx(vip.transfer, c.from_user.id, target)
    except GameError as e:
        await alert(c, str(e))
        return
    await notify(c.bot, [(target, f"🎁 Вам передали {vip.name(level)} VIP!")])
    await c.answer("VIP передан")
    await vip_home(c, db)


# ---------- кейсы ----------
def _price(spec) -> str:
    return money(spec[2]) if spec[1] == "G" else f"{_amount(spec[2])} кредитов"


def _case_img(case_id):
    key = f"case_{case_id}"
    return key if media.has(key) else "cases"


async def _reward_text(db, kind, ref, amount) -> str:
    if kind == "money":
        return f"💰 {money(amount)}"
    if kind == "credits":
        return f"💎 {_amount(amount)} кредитов"
    if kind == "vip":
        return f"👑 {vip.name(amount)} VIP"
    if kind == "car":
        m = await db.read(lambda c, r: c.execute("SELECT name FROM car_models WHERE id=?", (r,)).fetchone(), ref)
        return f"🚗 {esc(m['name'] if m else ref)}"
    item = await db.read(catalog.get, ref)
    return f"🎒 {esc(item['name'] if item else ref)} × {amount}"


@router.message(Command("cases"))
@router.callback_query(F.data == "cases")
async def cases_home(event, db):
    uid = event.from_user.id
    owned = await db.read(lambda c, u: {cid: inventory.amount_of(c, u, cases.item_id(cid)) for cid in CASES}, uid)
    rows = [(f"{spec[0]} · {gshort(spec[2]) if spec[1] == 'G' else str(spec[2]) + ' кр.'}" + (f" · есть {owned[cid]}" if owned[cid] else ""), f"case:{cid}") for cid, spec in CASES.items()]
    rows.append(("📜 Мои награды", "caseh"))
    await reply(event, "🎁 <b>Кейсы</b>\nТолько игровая валюта. Шансы каждого кейса видны до открытия.", _kb(rows), image="cases")


async def _case_screen(event, db, case_id, prefix=""):
    spec = CASES.get(case_id)
    if spec is None:
        await alert(event, "Такого кейса нет")
        return
    have, today = await db.read(lambda c, u: (inventory.amount_of(c, u, cases.item_id(case_id)), cases.opened_today(c, u, case_id, int(time.time()))), event.from_user.id)
    lines = [f"🎁 <b>{spec[0]}</b> · {_price(spec)}", spec[4], f"У тебя: {have} · открыто за сутки: {today}/{spec[3]}", SEP, "<b>Шансы (всего 100%)</b>"]
    for pct, kind, ref, amount in cases.chances(case_id):
        lines.append(f"{pct:g}% — {await _reward_text(db, kind, ref, amount)}")
    rows = []
    if have:
        rows.append((f"🔓 Открыть ({have})", f"caseo:{case_id}:{uuid.uuid4().hex[:12]}"))
    rows.append((f"🛒 Купить за {gshort(spec[2]) if spec[1] == 'G' else str(spec[2]) + ' кр.'}", f"caseb:{case_id}"))
    await reply(event, prefix + "\n".join(lines), _kb(rows, back=("⬅️ Кейсы", "cases")), image=_case_img(case_id))


@router.callback_query(F.data.startswith("case:"))
async def cb_case(c: CallbackQuery, db):
    await _case_screen(c, db, c.data.split(":", 1)[1])


@router.callback_query(F.data.startswith("caseb:"))
async def cb_case_confirm(c: CallbackQuery, db):
    case_id = c.data.split(":", 1)[1]
    spec = CASES.get(case_id)
    if spec is None:
        await alert(c, "Такого кейса нет")
        return
    await reply(c, f"🛒 <b>Купить {spec[0]}?</b>\nЦена: {_price(spec)}", confirm_kb(f"casebok:{case_id}", f"case:{case_id}", "✅ Купить"), image=_case_img(case_id))


@router.callback_query(F.data.startswith("casebok:"))
async def cb_case_buy(c: CallbackQuery, db):
    case_id = c.data.split(":", 1)[1]
    try:
        await db.tx(cases.buy, c.from_user.id, case_id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Кейс куплен")
    await _case_screen(c, db, case_id)


@router.callback_query(F.data.startswith("caseo:"))
async def cb_case_open(c: CallbackQuery, db):
    _, case_id, nonce = c.data.split(":")
    try:
        res = await db.tx(cases.open_case, c.from_user.id, case_id, nonce)
    except GameError as e:
        await alert(c, str(e))
        return
    await render(c, f"🎲 <b>Открываем «{res['case']}»…</b>\n▰▰▰▰▱▱▱▱", None, image=_case_img(case_id))
    await asyncio.sleep(OPEN_DELAY)
    text = f"🎉 <b>Выпало:</b> {await _reward_text(db, res['kind'], res['ref'], res['amount'])}\nШанс: {res['chance']:g}%"
    if res.get("compensation"):
        text += f"\nУ тебя уже есть такой или лучший VIP: компенсация {res['compensation']} кредитов."
    have = await db.read(inventory.amount_of, c.from_user.id, cases.item_id(case_id))
    rows = [(f"🔓 Открыть ещё ({have})", f"caseo:{case_id}:{uuid.uuid4().hex[:12]}")] if have else []
    await reply(c, text, _kb(rows + [("📋 К кейсу", f"case:{case_id}")], back=("⬅️ Кейсы", "cases")), image=_case_img(case_id))


@router.callback_query(F.data == "caseh")
async def cb_case_history(c: CallbackQuery, db):
    rows = await db.read(cases.history, c.from_user.id, 12)
    lines = ["📜 <b>Мои награды из кейсов</b>"]
    for r in rows:
        lines.append(f"{time.strftime('%d.%m %H:%M', time.localtime(r['created_at']))} · {CASES.get(r['case_id'], (r['case_id'],))[0]}: "
                     f"{await _reward_text(db, r['reward_kind'], r['reward_ref'], r['reward_amount'])}" + (f" ({esc(r['note'])})" if r["note"] else ""))
    if not rows:
        lines.append("Пока ничего не открывал.")
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Кейсы", "cases")), image="cases")


# ---------- админ ----------
async def _credit_cmd(m: Message, db, sign):
    p = (m.text or "").split()[1:]
    if len(p) < 2 or not p[0].isdigit() or not p[1].isdigit() or int(p[1]) == 0:
        await m.answer(f"Формат: /{'givecredit' if sign > 0 else 'takecredit'} ID КОЛ-ВО [причина]")
        return
    try:
        delta = await db.tx(service.credit_edit, m.from_user.id, int(p[0]), sign * int(p[1]), " ".join(p[2:]) or "—")
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"Кредиты игрока {p[0]} изменены на {delta:+d}.")


@router.message(Command("givecredit"))
async def cmd_givecredit(m: Message, db):
    await _credit_cmd(m, db, 1)


@router.message(Command("takecredit"))
async def cmd_takecredit(m: Message, db):
    await _credit_cmd(m, db, -1)


@router.message(Command("givevip"))
async def cmd_givevip(m: Message, db):
    p = (m.text or "").split()[1:]
    names = {str(k): k for k in VIP_LEVELS} | {v[0].lower(): k for k, v in VIP_LEVELS.items()} | {"0": 0}
    if len(p) < 2 or not p[0].isdigit() or p[1].lower() not in names:
        await m.answer("Формат: /givevip ID УРОВЕНЬ(0–6 или название) [причина]")
        return
    level = names[p[1].lower()]
    try:
        await db.tx(lambda c, a, t, v, r: service.set_vip(c, a, t, v, r) or True, m.from_user.id, int(p[0]), level, " ".join(p[2:]) or "—")
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"VIP игрока {p[0]}: {vip.name(level)}.")
