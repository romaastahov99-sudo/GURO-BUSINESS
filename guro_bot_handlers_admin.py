"""Панель «Администрация» и админ-команды. Права проверяют сервисы (guro.admin), а не только видимость кнопок."""
import asyncio
import logging
import os
import shutil
import tempfile
import time
import uuid

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_perms as perms
import guro_admin_service as service
from guro_bot_common import alert, fail, notify, reply
from guro_db_backup import backup_verified, gunzip_to, gzip_copy, list_backups, read_summary
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, fmt_wait, gshort, money
import guro_game_assets as asset_svc
import guro_game_cars as car_svc
import guro_game_catalog as catalog
import guro_game_economy as economy
import guro_game_penalties as penalties
import guro_game_settings as game_settings
from guro_game_data import PAGE_SIZE

router = Router()
log = logging.getLogger(__name__)
NO_IMAGE = None  # служебные экраны без картинки: подписи длинные


# ---------- утилиты ----------
def _stamp(ts) -> str:
    return time.strftime("%d.%m %H:%M", time.localtime(ts)) if ts else "—"


def _args(m: Message):
    return (m.text or "").split()[1:]


def _int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _duration(token: str):
    """30m / 2h / 7d / perm -> секунды или None (бессрочно). ValueError при ошибке."""
    token = token.lower()
    if token in ("perm", "навсегда", "0"):
        return None
    units = {"m": 60, "h": 3600, "d": 86400}
    if token[-1:] in units and token[:-1].isdigit() and int(token[:-1]) > 0:
        return int(token[:-1]) * units[token[-1]]
    raise ValueError


def _name(u) -> str:
    return clip(u["first_name"] or u["username"] or "Игрок", 20)


async def _guard(event, db, perm=None) -> bool:
    uid = event.from_user.id
    role = await db.read(lambda c, u: perms.role_of(c, u), uid)
    if role is None or (perm and not perms.can(role, perm)):
        await fail(event, "⛔ Эта функция доступна только администрации.")
        return False
    return True


async def _run(event, db, fn, *args, **kw):
    """Выполняет сервис в транзакции; GameError показывает администратору. None — ошибка."""
    try:
        return await db.tx(fn, *args, **kw)
    except GameError as e:
        await fail(event, str(e))
        return None


async def _read(event, db, fn, *args):
    try:
        return await db.read(fn, *args)
    except GameError as e:
        await fail(event, str(e))
        return None


def _kb(rows, back="adm"):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text="⬅️ Панель", callback_data=back)
    kb.adjust(1)
    return kb.as_markup()


# ---------- главная панель ----------
SECTIONS = [  # (подпись, callback, право)
    ("👥 Игроки", "admpl", "player.view"), ("🚩 Подозрительные", "admfl", "flags"),
    ("🔨 Наказания", "admpena", "penalty.warn"), ("📦 Каталог предметов", "admit:0", "item.edit"),
    ("📊 Статистика", "admst", "stats"), ("🧪 Целостность данных", "admint", "integrity"),
    ("🔨 Аукционы", "admauc", "auction.edit"), ("📜 История админов", "admlog:0", "adminlog"), ("⚙️ Настройки", "admset", "settings.edit"),
    ("🧾 Ошибки", "admerr", "errors"), ("🗄 Резервная копия", "admbk", "backup"),
]


async def _panel(event, db):
    role = await db.read(lambda c, u: perms.role_of(c, u), event.from_user.id)
    kb = InlineKeyboardBuilder()
    for text, data, perm in SECTIONS:
        if perms.can(role, perm):
            kb.button(text=text, callback_data=data)
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(2)
    text = (f"🛠 <b>Администрация GURO</b>\nТвоя роль: <b>{esc(perms.title(role))}</b>\n{SEP}\n"
            "Команды: /find, /givemoney, /takemoney, /setbalance, /giveitem, /takeitem, /item, /newitem, /itemset, "
            "/itemon, /itemoff, /vip, /unvip, /setlevel, /warn, /ban, /unban, /freeze, /snapshot, /snapshots, /restore, "
            "/resetplayer, /setting, /roles, /setrole, /delrole, /backup. Формат смотри в /adminhelp.")
    await reply(event, text, kb.as_markup())


@router.message(Command("admin"))
@router.callback_query(F.data == "adm")
async def admin_panel(event, db):
    if await _guard(event, db):
        await _panel(event, db)


ADMIN_HELP = (
    "🛠 <b>Админ-команды</b> (ID — Telegram ID игрока)\n"
    "/find текст — найти игрока (ID, @username, имя)\n"
    "/givemoney ID СУММА [причина] · /takemoney ID СУММА [причина]\n"
    "/setbalance ID СУММА [причина] — с подтверждением\n"
    "/giveitem ID ПРЕДМЕТ КОЛ-ВО [причина] · /takeitem ID ПРЕДМЕТ КОЛ-ВО [причина]\n"
    "/item текст — поиск по каталогу · /newitem id|Название|категория|редкость|цена|описание\n"
    "/itemset ID_ПРЕДМЕТА поле значение · /itemon ID · /itemoff ID\n"
    "/vip ID · /unvip ID · /setlevel ID УРОВЕНЬ\n"
    "/warn ID причина · /ban ID срок причина (30m, 2h, 7d, perm) · /unban ID · /freeze ID срок причина\n"
    "/snapshot ID [причина] · /snapshots ID · /restore ID НОМЕР_СНИМКА · /resetplayer ID\n"
    "/setting ключ значение [причина] · /roles · /setrole ID роль · /delrole ID\n"
    "/givecar ID МОДЕЛЬ · /takecar НОМЕР_АВТО [ID_кому] · /car НОМЕР · /carmodels · /newcar id|Название|класс|редкость|цена|рыночная|скорость|лимит · /carset модель поле значение\n"
    "/eventnew Название|метрика|часы|описание · /eventreward ID места тип значение [кол-во] · /eventstart ID · /eventend ID · /eventcancel ID · /eventlist\n"
    "/newspost Заголовок|Текст · /newshide ID\n"
    "/giveasset ID ТИП · /takeasset НОМЕР [ID_кому] · /assettypes · /newasset id|Название|редкость|цена|содержание|доход_в_час|лимит · /assetset ТИП поле значение\n"
    "/mkcancel НОМЕР [причина] — снять предложение энергорынка\n"
    "/corpeventnew Название|метрика|часы|описание — соревнование корпораций\n"
    "/seasonnew Название|дней · /seasonend\n"
    "/givecredit ID N · /takecredit ID N · /givevip ID уровень\n"
    "/acorpinfo НОМЕР · /acorpdisband НОМЕР причина\n"
    "/ccnew код|Город|Название|предмет|кол-во|награда|редкость · /ccoff НОМЕР · /ccon НОМЕР · /tripend НОМЕР_ПОЕЗДКИ\n"
    "/repadjust ID ±N причина · /repinfo ID · /revdel НОМЕР причина · /appeals · /appealdo НОМЕР accept|reject [±N] комментарий\n"
    "/backup — прислать проверенную копию базы · /dbinfo — сведения о базе и копиях · /restoredb — восстановить базу из файла (только владелец)"
)


@router.message(Command("adminhelp"))
async def admin_help(m: Message, db):
    if await _guard(m, db):
        await m.answer(ADMIN_HELP)


# ---------- игроки ----------
@router.callback_query(F.data == "admpl")
async def cb_players(c: CallbackQuery, db):
    rows = await _read(c, db, lambda conn, a: service.recent_players(conn, a), c.from_user.id)
    if rows is None:
        return
    rows_kb = [(f"{_name(u)} · {u['user_id']}", f"admp:{u['user_id']}") for u in rows]
    await reply(c, "👥 <b>Игроки</b>\nПоследние активные. Найти конкретного: /find ID, @username или имя.", _kb(rows_kb))


@router.message(Command("find"))
async def cmd_find(m: Message, db):
    query = " ".join(_args(m))
    rows = await _read(m, db, lambda conn, a, q: service.find_players(conn, a, q), m.from_user.id, query)
    if rows is None:
        return
    if not rows:
        await m.answer("Никого не найдено.")
        return
    await m.answer("🔎 Найдено:", reply_markup=_kb([(f"{_name(u)} · {u['user_id']}", f"admp:{u['user_id']}") for u in rows]))


def _card_text(d) -> str:
    u = d["user"]
    lines = [
        f"👤 <b>{esc(_name(u))}</b> (@{esc(u['username'] or '—')})  🆔 <code>{u['user_id']}</code>",
        f"Роль: {esc(perms.title(d['role']))} · Уровень {u['level']} · XP {u['xp']} · VIP {'да' if u['vip'] else 'нет'}",
        f"Последняя активность: {_stamp(u['last_seen'])} · Регистрация: {esc(str(u['created_at'])[:10])}",
        SEP,
        f"💰 Наличные: {money(u['balance'])}\n🏦 Счёт: {money(u['bank'])}\n💼 Вклады: {d['deposits'][0]} шт. на {money(d['deposits'][1])}",
    ]
    if d["loan"]:
        lines.append(f"💳 Кредит: {money(d['loan']['principal'])} ({esc(d['loan']['status'])})")
    lines.append(SEP)
    lines.append("🎒 Предметы: " + (", ".join(f"{esc(i['name'])} ×{i['amount']}" for i in d["items"][:6]) or "нет"))
    lines.append("🏪 Бизнесы: " + (", ".join(f"{esc(b['name'])} ×{b['c']}" for b in d["businesses"]) or "нет"))
    lines.append(SEP)
    if d["block"]:
        until = "навсегда" if d["block"]["expires_at"] is None else f"до {_stamp(d['block']['expires_at'])}"
        lines.append(f"⛔ {esc(d['block']['kind'])} {until}: {esc(d['block']['reason'])}")
    lines.append(f"🚩 Открытых подозрений: {d['flags']} · 📸 Снимков: {d['snapshots']} · Наказаний: {len(d['penalties'])}")
    return "\n".join(lines)


def _card_kb(uid):
    kb = InlineKeyboardBuilder()
    kb.button(text="📜 История", callback_data=f"admh:{uid}:all:a:0")
    kb.button(text="🎒 Предметы", callback_data=f"admi:{uid}")
    kb.button(text="🔨 Наказания", callback_data=f"admpen:{uid}")
    kb.button(text="📸 Снимок", callback_data=f"admsnap:{uid}")
    for label, amount in (("+1 тыс", 1000), ("+10 тыс", 10000), ("+100 тыс", 100000), ("−1 тыс", -1000), ("−10 тыс", -10000), ("−100 тыс", -100000)):
        kb.button(text=f"💰 {label}", callback_data=f"admm:{uid}:{amount}")
    kb.button(text="⬅️ Панель", callback_data="adm")
    kb.adjust(2, 2, 3, 3, 1)
    return kb.as_markup()


async def _show_card(event, db, uid):
    d = await _read(event, db, lambda conn, a, u: service.player_card(conn, a, u), event.from_user.id, uid)
    if d is not None:
        await reply(event, _card_text(d), _card_kb(uid))


@router.callback_query(F.data.startswith("admp:"))
async def cb_card(c: CallbackQuery, db):
    uid = _int(c.data.split(":", 1)[1])
    if uid is not None:
        await _show_card(c, db, uid)


@router.message(Command("player"))
async def cmd_player(m: Message, db):
    uid = _int((_args(m) or [None])[0])
    if uid is None:
        await m.answer("Формат: /player ID")
        return
    await _show_card(m, db, uid)


@router.callback_query(F.data.startswith("admm:"))
async def cb_money(c: CallbackQuery, db):
    _, uid, amount = c.data.split(":")
    delta = await _run(c, db, service.money_edit, c.from_user.id, int(uid), int(amount), "быстрая кнопка")
    if delta is None:
        return
    await c.answer(f"Баланс изменён на {money(delta)}")
    await _show_card(c, db, int(uid))


# ---------- история ----------
KIND_ICON = {"money": "💰", "item": "🎒", "admin": "🛠", "pen": "🔨", "flag": "🚩"}
REASONS = {"admin_money": "админ: изменение баланса", "admin_give": "админ: выдача предмета", "admin_take": "админ: изъятие",
           "admin_set_balance": "админ: установка баланса", "admin_restore": "админ: восстановление", "admin_reset": "админ: сброс",
           "business_income": "доход предприятий", "auction_bid": "аукцион: ставка", "auction_refund": "аукцион: возврат ставки", "auction_sale": "аукцион: выручка", "auction_win": "аукцион: выигранный лот", "auction_return": "аукцион: возврат предмета", "auction_escrow": "аукцион: предмет в эскроу", "transfer_out": "перевод: отправлено", "transfer_in": "перевод: получено", "sell_ores": "продажа руды", "daily_bonus": "ежедневный бонус",
           "level_reward": "награда за уровень", "mining": "добыча в шахте", "bank_deposit": "банк: пополнение счёта",
           "bank_withdraw": "банк: снятие", "term_open": "вклад: открытие", "term_payout": "вклад: выплата",
           "term_early": "вклад: досрочное закрытие", "loan_take": "кредит: получение", "loan_repay": "кредит: погашение",
           "loan_autopay": "кредит: автосписание", "buy_business": "покупка предприятия", "move_city": "переезд",
           "referral_inviter": "реферал: пригласивший", "referral_new": "реферал: новичок"}


def _line(r) -> str:
    head = f"{_stamp(r['ts'])} {KIND_ICON.get(r['kind'], '•')} "
    base = esc(REASONS.get(str(r["reason"]).split(":", 1)[0], str(r["reason"])[:50]))
    who = r["actor"] or "система/игрок"
    if r["kind"] in ("money", "item"):
        delta = r["delta"]
        unit = "G" if r["kind"] == "money" else f"× {esc(r['subject'])}"
        place = f" ({'счёт' if r['subject'] == 'bank' else 'нал'})" if r["kind"] == "money" else ""
        before = r["after"] - delta
        return (f"{head}{'+' if delta > 0 else ''}{delta:,}".replace(",", " ") + f" {unit}{place}\n   {base} · {esc(who)}\n"
                f"   было {before:,} → стало {r['after']:,} · id {esc(r['op'])}".replace(",", " "))
    return f"{head}{esc(r['subject'])}: {base}\n   {esc(who)}"


@router.callback_query(F.data.startswith("admh:"))
async def cb_history(c: CallbackQuery, db):
    _, uid, flt, period, page = c.data.split(":")
    uid, page = int(uid), int(page)
    res = await _read(c, db, lambda conn, a, u, f, p, n: service.player_history(conn, a, u, f, p, n),
                      c.from_user.id, uid, flt, period, page)
    if res is None:
        return
    rows, total = res
    names = {"all": "все", "money": "деньги", "items": "предметы", "admin": "админ", "susp": "подозрения"}
    pnames = {"d": "сутки", "w": "неделя", "m": "месяц", "a": "всё время"}
    lines = [f"📜 <b>История игрока {uid}</b>", f"Фильтр: {names[flt]} · период: {pnames[period]} · записей: {total}", SEP]
    lines += [_line(r) for r in rows] or ["Записей нет."]
    kb = InlineKeyboardBuilder()
    for f, label in (("all", "Все"), ("money", "💰"), ("items", "🎒"), ("admin", "🛠"), ("susp", "🚩")):
        kb.button(text=("•" if f == flt else "") + label, callback_data=f"admh:{uid}:{f}:{period}:0")
    for p, label in (("d", "Сутки"), ("w", "Неделя"), ("m", "Месяц"), ("a", "Всё")):
        kb.button(text=("•" if p == period else "") + label, callback_data=f"admh:{uid}:{flt}:{p}:0")
    if page > 0:
        kb.button(text="◀️", callback_data=f"admh:{uid}:{flt}:{period}:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"admh:{uid}:{flt}:{period}:{page + 1}")
    kb.button(text="👤 Карточка", callback_data=f"admp:{uid}")
    kb.adjust(5, 4, 2, 1)
    text = "\n".join(lines)
    await reply(c, text[:3900], kb.as_markup())


@router.callback_query(F.data.startswith("admi:"))
async def cb_items_of(c: CallbackQuery, db):
    uid = _int(c.data.split(":", 1)[1])
    d = await _read(c, db, lambda conn, a, u: service.player_card(conn, a, u), c.from_user.id, uid)
    if d is None:
        return
    lines = [f"🎒 <b>Предметы игрока {uid}</b>"] + [f"• {esc(i['name'])} (<code>{esc(i['item'])}</code>) ×{i['amount']}" for i in d["items"]]
    if not d["items"]:
        lines.append("Пусто.")
    await reply(c, "\n".join(lines), _kb([("👤 Карточка", f"admp:{uid}")], back="adm"))


# ---------- подтверждения ----------
def _confirm_kb(token):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Подтвердить", callback_data=f"admc:{token}")
    kb.button(text="↩️ Отмена", callback_data=f"admx:{token}")
    kb.adjust(2)
    return kb.as_markup()


async def _ask(m: Message, db, action, params, reason):
    res = await _run(m, db, service.request, m.from_user.id, action, params, reason)
    if res:
        token, preview = res
        await m.answer(f"⚠️ <b>Подтверди действие</b>\n{esc(preview)}\nПричина: {esc(reason)}", reply_markup=_confirm_kb(token))


@router.callback_query(F.data.startswith("admc:"))
async def cb_confirm(c: CallbackQuery, db):
    notes = []
    preview = await _run(c, db, service.confirm, c.from_user.id, c.data.split(":", 1)[1], notes)
    if notes:
        await notify(c.bot, notes)
    if preview is not None:
        await reply(c, f"✅ Выполнено:\n{esc(preview)}", _kb([], back="adm"))


@router.callback_query(F.data.startswith("admx:"))
async def cb_cancel(c: CallbackQuery, db):
    await db.tx(service.cancel, c.from_user.id, c.data.split(":", 1)[1])
    await reply(c, "Отменено.", _kb([], back="adm"))


# ---------- команды: деньги и предметы ----------
def _reason(parts, start):
    return " ".join(parts[start:]) or "—"


async def _money_cmd(m: Message, db, sign):
    p = _args(m)
    target, amount = (_int(p[0]), _int(p[1])) if len(p) >= 2 else (None, None)
    if target is None or amount is None or amount <= 0:
        await m.answer(f"Формат: /{'givemoney' if sign > 0 else 'takemoney'} ID СУММА [причина]")
        return
    delta = await _run(m, db, service.money_edit, m.from_user.id, target, sign * amount, _reason(p, 2))
    if delta is not None:
        await m.answer(f"Готово: баланс игрока {target} изменён на {money(delta)}.")


@router.message(Command("givemoney", "grant"))
async def cmd_givemoney(m: Message, db):
    await _money_cmd(m, db, 1)


@router.message(Command("takemoney"))
async def cmd_takemoney(m: Message, db):
    await _money_cmd(m, db, -1)


@router.message(Command("setbalance"))
async def cmd_setbalance(m: Message, db):
    p = _args(m)
    target, value = (_int(p[0]), _int(p[1])) if len(p) >= 2 else (None, None)
    if target is None or value is None:
        await m.answer("Формат: /setbalance ID СУММА [причина]")
        return
    await _ask(m, db, "set_balance", {"target": target, "value": value}, _reason(p, 2))


@router.message(Command("giveitem", "ore"))
async def cmd_giveitem(m: Message, db):
    p = _args(m)
    target, qty = (_int(p[0]), _int(p[2])) if len(p) >= 3 else (None, None)
    if target is None or qty is None:
        await m.answer("Формат: /giveitem ID ПРЕДМЕТ КОЛ-ВО [причина]. Поиск предмета: /item текст")
        return
    res = await _run(m, db, service.give_item, m.from_user.id, target, p[1], qty, _reason(p, 3))
    if res:
        item, after = res
        await m.answer(f"Выдано: {esc(item['name'])} × {qty} игроку {target}. Теперь у него {after}.")


@router.message(Command("takeitem"))
async def cmd_takeitem(m: Message, db):
    p = _args(m)
    target, qty = (_int(p[0]), _int(p[2])) if len(p) >= 3 else (None, None)
    if target is None or qty is None or qty <= 0:
        await m.answer("Формат: /takeitem ID ПРЕДМЕТ КОЛ-ВО [причина]")
        return
    if qty > 100:  # большие изъятия — только с подтверждением
        await _ask(m, db, "take_item", {"target": target, "item": p[1], "qty": qty}, _reason(p, 3))
        return
    res = await _run(m, db, service.take_item, m.from_user.id, target, p[1], qty, _reason(p, 3))
    if res:
        item, taken = res
        await m.answer(f"Изъято: {esc(item['name'])} × {taken} у игрока {target}.")


# ---------- каталог ----------
def _item_text(item, holders, total):
    flags = "".join(f"{n}:{'да' if item[k] else 'нет'} " for n, k in (("прод", "sellable"), ("торг", "tradable"), ("исп", "usable")))
    lines = [
        f"📦 <b>{esc(item['name'])}</b>  <code>{esc(item['id'])}</code>",
        f"Категория: {esc(item['category'])} · Редкость: {esc(catalog.RARITY_TITLES.get(item['rarity'], item['rarity']))}",
        f"Стоимость: {money(item['value'])} · {flags}",
        f"Получение: {esc(item['source'] or '—')} · {'✅ включён' if item['enabled'] else '⛔ отключён'}",
        esc(item["description"] or ""),
        SEP,
        f"Всего в мире: {total}",
    ] + [f"• {esc(clip(h['first_name'] or h['user_id'], 18))} ({h['user_id']}): {h['amount']}" for h in holders]
    return "\n".join(lines)


@router.callback_query(F.data.startswith("admit:"))
async def cb_catalog(c: CallbackQuery, db):
    page = int(c.data.split(":", 1)[1])
    if not await _guard(c, db, "item.edit"):
        return
    rows, total = await db.read(catalog.page, page * PAGE_SIZE, PAGE_SIZE)
    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(text=f"{'' if r['enabled'] else '⛔ '}{r['name']} · {r['id']}", callback_data=f"admiti:{r['id']}")
    if page > 0:
        kb.button(text="◀️", callback_data=f"admit:{page - 1}")
    if (page + 1) * PAGE_SIZE < total:
        kb.button(text="▶️", callback_data=f"admit:{page + 1}")
    kb.button(text="⬅️ Панель", callback_data="adm")
    kb.adjust(1)
    await reply(c, f"📦 <b>Каталог предметов</b> ({total})\nПоиск: /item текст · создать: /newitem", kb.as_markup())


@router.callback_query(F.data.startswith("admiti:"))
async def cb_item_card(c: CallbackQuery, db):
    await _show_item(c, db, c.data.split(":", 1)[1])


async def _show_item(c, db, item_id):
    res = await _read(c, db, lambda conn, a, i: service.item_get(conn, a, i), c.from_user.id, item_id)
    if res is None:
        return
    item, holders, total = res
    kb = InlineKeyboardBuilder()
    kb.button(text="⛔ Отключить" if item["enabled"] else "✅ Включить", callback_data=f"admitt:{item_id}")
    kb.button(text="⬅️ Каталог", callback_data="admit:0")
    kb.adjust(1)
    await reply(c, _item_text(item, holders, total), kb.as_markup())


@router.callback_query(F.data.startswith("admitt:"))
async def cb_item_toggle(c: CallbackQuery, db):
    item_id = c.data.split(":", 1)[1]
    item = await db.read(catalog.get, item_id)
    if item is None:
        await alert(c, "Предмет не найден")
        return
    if await _run(c, db, lambda conn, a, i, v: service.item_edit(conn, a, i, "enabled", str(v)) or True,
                  c.from_user.id, item_id, 0 if item["enabled"] else 1) is None:
        return
    await _show_item(c, db, item_id)


@router.message(Command("item"))
async def cmd_item(m: Message, db):
    if not await _guard(m, db, "item.edit"):
        return
    rows = await db.read(catalog.search, " ".join(_args(m)))
    if not rows:
        await m.answer("Ничего не найдено.")
        return
    await m.answer("🔎 Каталог:", reply_markup=_kb([(f"{r['name']} · {r['id']}", f"admiti:{r['id']}") for r in rows]))


@router.message(Command("newitem"))
async def cmd_newitem(m: Message, db):
    raw = (m.text or "").partition(" ")[2]
    parts = [x.strip() for x in raw.split("|")]
    if len(parts) < 5 or _int(parts[4]) is None:
        await m.answer("Формат: /newitem id|Название|категория|редкость|цена|описание\nРедкость: " + ", ".join(catalog.RARITIES))
        return
    desc = parts[5] if len(parts) > 5 else ""
    ok = await _run(m, db, lambda conn, a, *x: service.item_create(conn, a, *x) or True,
                    m.from_user.id, parts[0], parts[1], parts[2], parts[3], _int(parts[4]), desc)
    if ok:
        await m.answer(f"Предмет создан: {esc(parts[1])} ({esc(parts[0])}).")


@router.message(Command("itemset"))
async def cmd_itemset(m: Message, db):
    p = _args(m)
    if len(p) < 3:
        await m.answer("Формат: /itemset ID_ПРЕДМЕТА поле значение\nПоля: " + ", ".join(catalog.EDITABLE))
        return
    try:
        ok = await _run(m, db, lambda conn, a, i, f, v: service.item_edit(conn, a, i, f, v) or True, m.from_user.id, p[0], p[1], " ".join(p[2:]))
    except ValueError:
        await m.answer("Некорректное значение.")
        return
    if ok:
        await m.answer("Сохранено.")


@router.message(Command("itemon", "itemoff"))
async def cmd_itemtoggle(m: Message, db):
    p = _args(m)
    if not p:
        await m.answer("Формат: /itemon ID или /itemoff ID")
        return
    value = "1" if (m.text or "").startswith("/itemon") else "0"
    if await _run(m, db, lambda conn, a, i, v: service.item_edit(conn, a, i, "enabled", v) or True, m.from_user.id, p[0], value):
        await m.answer("Готово.")


# ---------- VIP / уровень ----------
@router.message(Command("vip", "unvip"))
async def cmd_vip(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None:
        await m.answer("Формат: /vip ID или /unvip ID")
        return
    value = 0 if (m.text or "").startswith("/unvip") else 1
    if await _run(m, db, lambda conn, a, t, v: service.set_vip(conn, a, t, v) or True, m.from_user.id, target, value):
        await m.answer("VIP выдан." if value else "VIP снят.")


@router.message(Command("setlevel"))
async def cmd_setlevel(m: Message, db):
    p = _args(m)
    target, level = (_int(p[0]), _int(p[1])) if len(p) >= 2 else (None, None)
    if target is None or level is None:
        await m.answer("Формат: /setlevel ID УРОВЕНЬ [причина]")
        return
    if await _run(m, db, lambda conn, a, t, lv, r: service.set_level(conn, a, t, lv, r) or True, m.from_user.id, target, level, _reason(p, 2)):
        await m.answer("Уровень изменён.")


# ---------- наказания ----------
@router.message(Command("warn"))
async def cmd_warn(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None or len(p) < 2:
        await m.answer("Формат: /warn ID причина")
        return
    if await _run(m, db, service.punish, m.from_user.id, target, "warn", None, _reason(p, 1)):
        await m.answer("Предупреждение записано.")


async def _timed(m: Message, db, kind):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None or len(p) < 3:
        await m.answer(f"Формат: /{kind} ID срок причина (срок: 30m, 2h, 7d, perm)")
        return
    try:
        seconds = _duration(p[1])
    except ValueError:
        await m.answer("Срок: 30m, 2h, 7d или perm.")
        return
    reason = _reason(p, 2)
    if kind == "ban" and seconds is None:
        await _ask(m, db, "ban", {"target": target}, reason)
        return
    if await _run(m, db, service.punish, m.from_user.id, target, kind, seconds, reason):
        await m.answer("Наказание применено.")


@router.message(Command("ban"))
async def cmd_ban(m: Message, db):
    await _timed(m, db, "ban")


@router.message(Command("freeze"))
async def cmd_freeze(m: Message, db):
    await _timed(m, db, "freeze")


@router.message(Command("unban", "unfreeze"))
async def cmd_unban(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None:
        await m.answer("Формат: /unban ID")
        return
    if await _run(m, db, service.unpunish, m.from_user.id, target, _reason(p, 1)):
        await m.answer("Блокировка снята.")


def _pen_line(p) -> str:
    until = "навсегда" if p["expires_at"] is None else f"до {_stamp(p['expires_at'])}"
    return f"#{p['id']} {esc(p['kind'])} · {p['status']} · {until}\n   {esc(clip(p['reason'], 60))} (админ {p['admin_id']})"


@router.callback_query(F.data.startswith("admpen:"))
async def cb_pen_user(c: CallbackQuery, db):
    uid = int(c.data.split(":", 1)[1])
    d = await _read(c, db, lambda conn, a, u: service.player_card(conn, a, u), c.from_user.id, uid)
    if d is None:
        return
    lines = [f"🔨 <b>Наказания игрока {uid}</b>"] + [_pen_line(p) for p in d["penalties"]] if d["penalties"] else [f"🔨 Наказаний у игрока {uid} нет."]
    lines.append("\n/warn, /ban, /freeze, /unban — см. /adminhelp")
    await reply(c, "\n".join(lines), _kb([("👤 Карточка", f"admp:{uid}")]))


@router.callback_query(F.data == "admpena")
async def cb_pen_active(c: CallbackQuery, db):
    if not await _guard(c, db, "penalty.warn"):
        return
    rows = await db.read(penalties.list_active)
    lines = ["🔨 <b>Активные блокировки</b>"] + ([f"игрок {p['user_id']}: " + _pen_line(p) for p in rows] or ["Нет."])
    await reply(c, "\n".join(lines), _kb([]))


# ---------- подозрительные операции ----------
def _flag_text(f) -> str:
    risk = {"low": "🟢 низкий", "medium": "🟡 средний", "high": "🟠 высокий", "critical": "🔴 критический"}.get(f["risk"], f["risk"])
    return (f"🚩 <b>Случай #{f['id']}</b> · {risk}\nИгрок: <code>{f['user_id']}</code>\nПравило: {esc(f['rule'])}\n"
            f"Причина: {esc(f['detail'])}\nВремя: {_stamp(f['created_at'])} · операция: {esc(f['op_id'] or '—')}\nСтатус: {esc(f['status'])}")


@router.callback_query(F.data == "admfl")
async def cb_flags(c: CallbackQuery, db):
    await _show_flags(c, db)


async def _show_flags(c, db):
    rows = await _read(c, db, lambda conn, a: service.flags_open(conn, a), c.from_user.id)
    if rows is None:
        return
    items = [(f"#{f['id']} · {f['risk']} · игрок {f['user_id']} · {f['rule']}", f"admf:{f['id']}") for f in rows]
    await reply(c, "🚩 <b>Подозрительные операции</b>\n" + ("Открытых случаев нет." if not rows else "Выбери случай для проверки. Автобанов нет — решение за тобой."), _kb(items))


@router.callback_query(F.data.startswith("admf:"))
async def cb_flag(c: CallbackQuery, db):
    fid = int(c.data.split(":", 1)[1])
    f = await _read(c, db, lambda conn, a, i: service.flag_get(conn, a, i), c.from_user.id, fid)
    if f is None:
        return
    rows = [("📜 История игрока", f"admh:{f['user_id']}:susp:a:0"), ("👤 Карточка игрока", f"admp:{f['user_id']}")]
    if f["status"] == "open":
        rows += [("✅ Проверено, всё нормально", f"admfa:{fid}:ok"), ("🗑 Отклонить подозрение", f"admfa:{fid}:dismiss"),
                 ("🧊 Заморозить аккаунт", f"admfa:{fid}:freeze")]
    await reply(c, _flag_text(f), _kb(rows, back="admfl"))


@router.callback_query(F.data.startswith("admfa:"))
async def cb_flag_act(c: CallbackQuery, db):
    _, fid, act = c.data.split(":")
    if await _run(c, db, lambda conn, a, i, x: service.flag_resolve(conn, a, i, x) or True, c.from_user.id, int(fid), act) is None:
        return
    await c.answer("Решение записано в журнал")
    await _show_flags(c, db)


# ---------- статистика, целостность, ошибки, журнал, настройки ----------
@router.callback_query(F.data == "admst")
async def cb_stats(c: CallbackQuery, db):
    s = await _read(c, db, lambda conn, a: service.server_stats(conn, a), c.from_user.id)
    if s is None:
        return
    text = (f"📊 <b>Статистика сервера</b>\nИгроков: {s['players']} · активны 24 ч: {s['active_24h']} · 7 дн.: {s['active_7d']}\n{SEP}\n"
            f"Денег у игроков: {money(s['money'])}\nВо вкладах: {money(s['in_deposits'])}\nДолги по кредитам: {money(s['debt'])}\n{SEP}\n"
            f"Предметов в инвентарях: {s['items']} (в каталоге {s['catalog']} видов)\nПредприятий: {s['businesses']}\n"
            f"Заблокировано: {s['banned']} · открытых подозрений: {s['flags']}\nЗаписей в журнале денег: {s['ledger']} · действий админов: {s['admin_actions']}")
    await reply(c, text, _kb([]))


@router.callback_query(F.data == "admint")
async def cb_integrity(c: CallbackQuery, db):
    issues = await _read(c, db, lambda conn, a: service.integrity(conn, a), c.from_user.id)
    if issues is None:
        return
    text = "🧪 <b>Проверка целостности</b>\n" + ("✅ Проблем не найдено." if not issues else "\n".join(f"⚠️ {esc(i)}" for i in issues[:20]))
    await reply(c, text, _kb([]))


@router.callback_query(F.data == "admerr")
async def cb_errors(c: CallbackQuery, db):
    rows = await _read(c, db, lambda conn, a: service.errors_recent(conn, a), c.from_user.id)
    if rows is None:
        return
    lines = ["🧾 <b>Последние ошибки</b>"] + [f"{_stamp(r['created_at'])} · {esc(r['where_'] or '')}\n   {esc(clip(r['message'], 160))}" for r in rows]
    if not rows:
        lines.append("Ошибок нет.")
    await reply(c, "\n".join(lines), _kb([]))


@router.callback_query(F.data.startswith("admlog:"))
async def cb_adminlog(c: CallbackQuery, db):
    page = int(c.data.split(":", 1)[1])
    res = await _read(c, db, lambda conn, a, p: service.admin_log_page(conn, a, p), c.from_user.id, page)
    if res is None:
        return
    rows, total = res
    lines = [f"📜 <b>История администрации</b> ({total})"]
    for r in rows:
        lines.append(f"{_stamp(r['created_at'])} · {esc(r['role'])} {r['admin_id']} · <b>{esc(r['action'])}</b>"
                     f"{' → ' + str(r['target_id']) if r['target_id'] else ''}\n   {esc(r['object'] or '')} {esc(r['old_value'] or '')}"
                     f" → {esc(r['new_value'] or '')} · {esc(clip(r['reason'] or '', 50))}")
    kb = InlineKeyboardBuilder()
    if page > 0:
        kb.button(text="◀️", callback_data=f"admlog:{page - 1}")
    if (page + 1) * 8 < total:
        kb.button(text="▶️", callback_data=f"admlog:{page + 1}")
    kb.button(text="⬅️ Панель", callback_data="adm")
    kb.adjust(2, 1)
    await reply(c, "\n".join(lines)[:3900], kb.as_markup())


@router.callback_query(F.data == "admset")
async def cb_settings(c: CallbackQuery, db):
    res = await _read(c, db, lambda conn, a: service.settings_list(conn, a), c.from_user.id)
    if res is None:
        return
    current, hist = res
    lines = ["⚙️ <b>Экономические настройки</b>"] + [f"• <code>{k}</code> = <b>{v}</b> (допустимо {lo}–{hi}) — {esc(d)}" for k, v, lo, hi, d in current]
    lines += ["", "Изменить: /setting ключ значение [причина] (покажу, что изменится, и спрошу подтверждение).", SEP, "<b>История</b>"]
    lines += [f"{_stamp(h['created_at'])} {esc(h['key'])}: {esc(h['old_value'])} → {esc(h['new_value'])} (админ {h['admin_id']})" for h in hist] or ["Изменений не было."]
    await reply(c, "\n".join(lines), _kb([]))


@router.message(Command("setting"))
async def cmd_setting(m: Message, db):
    p = _args(m)
    value = _int(p[1]) if len(p) >= 2 else None
    if value is None:
        await m.answer("Формат: /setting ключ значение [причина]. Ключи: " + ", ".join(game_settings.DEFS))
        return
    await _ask(m, db, "setting", {"key": p[0], "value": value}, _reason(p, 2))


@router.callback_query(F.data == "admbk")
async def cb_backup(c: CallbackQuery, db):
    if not await _guard(c, db, "backup"):
        return
    await _send_backup(c.bot, c.from_user.id, db)
    await c.answer("Копия отправлена")


async def _send_backup(bot, chat_id, db):
    """Проверенная копия, сжатая gzip, уходит в Telegram — это копия вне сервера."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            path, summary = await asyncio.to_thread(backup_verified, db.path, tmp, "manual")
        except ValueError as e:
            await bot.send_message(chat_id, f"⚠️ Копия не прошла проверку: {e}")
            return
        gz, sha = await asyncio.to_thread(gzip_copy, path)
        size_mb = os.path.getsize(gz) / 1024 / 1024
        if size_mb > 49:
            await bot.send_message(chat_id, f"⚠️ Копия ({size_mb:.0f} МБ) больше лимита Telegram. Скачай её с сервера.")
            return
        await bot.send_document(chat_id, FSInputFile(gz), caption=f"🗄 Копия базы GURO BUSINESS · игроков {summary['players']} · схема v{summary['schema']} · {size_mb:.1f} МБ\nsha256: {sha[:16]}…\nПроверена на целостность. Храни вне сервера.")


@router.message(Command("backup"))
async def cmd_backup(m: Message, db):
    if await _guard(m, db, "backup"):
        await _send_backup(m.bot, m.from_user.id, db)


# ---------- аукционы (админ) ----------
@router.callback_query(F.data == "admauc")
async def cb_adm_auctions(c: CallbackQuery, db):
    rows = await _read(c, db, lambda conn, a: service.auctions_active(conn, a), c.from_user.id)
    if rows is None:
        return
    items = [(f"Снять #{a['id']} · {clip(a['item_name'], 12)}×{a['qty']} · {gshort(a['current_bid'] or a['start_price'])}", f"admaucx:{a['id']}") for a in rows]
    await reply(c, "🔨 <b>Активные аукционы</b>\nКнопка снимает лот (ставки и предмет возвращаются). Нужно подтверждение.", _kb(items))


@router.callback_query(F.data.startswith("admaucx:"))
async def cb_adm_auction_cancel(c: CallbackQuery, db):
    aid = int(c.data.split(":", 1)[1])
    res = await _run(c, db, service.request, c.from_user.id, "auction_cancel", {"aid": aid, "target": None}, "решение администрации")
    if res:
        token, preview = res
        await reply(c, f"⚠️ <b>Подтверди действие</b>\n{esc(preview)}", _confirm_kb(token))


# ---------- снимки, восстановление, сброс ----------
@router.callback_query(F.data.startswith("admsnap:"))
async def cb_snap(c: CallbackQuery, db):
    uid = int(c.data.split(":", 1)[1])
    sid = await _run(c, db, service.snapshot, c.from_user.id, uid, "снимок из карточки")
    if sid is not None:
        await c.answer(f"Снимок #{sid} создан")


@router.message(Command("snapshot"))
async def cmd_snapshot(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None:
        await m.answer("Формат: /snapshot ID [причина]")
        return
    sid = await _run(m, db, service.snapshot, m.from_user.id, target, _reason(p, 1))
    if sid is not None:
        await m.answer(f"Снимок #{sid} создан.")


@router.message(Command("snapshots"))
async def cmd_snapshots(m: Message, db):
    target = _int((_args(m) or [None])[0])
    if target is None:
        await m.answer("Формат: /snapshots ID")
        return
    rows = await _read(m, db, lambda conn, a, t: service.snapshots_of(conn, a, t), m.from_user.id, target)
    if rows is not None:
        await m.answer("📸 Снимки:\n" + ("\n".join(f"#{r['id']} · {_stamp(r['created_at'])} · {esc(r['reason'])}" for r in rows) or "нет"))


@router.message(Command("restore"))
async def cmd_restore(m: Message, db):
    p = _args(m)
    target, snap = (_int(p[0]), _int(p[1])) if len(p) >= 2 else (None, None)
    if target is None or snap is None:
        await m.answer("Формат: /restore ID НОМЕР_СНИМКА [причина]")
        return
    await _ask(m, db, "restore", {"target": target, "snap": snap}, _reason(p, 2))


@router.message(Command("resetplayer"))
async def cmd_reset(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None:
        await m.answer("Формат: /resetplayer ID [причина]")
        return
    await _ask(m, db, "reset", {"target": target}, _reason(p, 1))


# ---------- роли ----------
@router.message(Command("roles"))
async def cmd_roles(m: Message, db):
    if not await _guard(m, db):
        return
    rows = await db.read(lambda conn: perms.list_roles(conn))
    await m.answer("👥 <b>Администрация</b>\n" + "\n".join(f"<code>{u}</code> — {esc(perms.title(r))}" for u, r, _ in rows))


@router.message(Command("setrole"))
async def cmd_setrole(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None or len(p) < 2:
        await m.answer("Формат: /setrole ID chief|admin|moderator")
        return
    if await _run(m, db, lambda conn, a, t, r: service.role_set(conn, a, t, r) or True, m.from_user.id, target, p[1]):
        await m.answer("Роль назначена.")


@router.message(Command("delrole"))
async def cmd_delrole(m: Message, db):
    target = _int((_args(m) or [None])[0])
    if target is None:
        await m.answer("Формат: /delrole ID")
        return
    if await _run(m, db, lambda conn, a, t: service.role_del(conn, a, t) or True, m.from_user.id, target):
        await m.answer("Роль снята.")


# ---------- автомобили (админ) ----------
@router.message(Command("givecar"))
async def cmd_givecar(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None or len(p) < 2:
        await m.answer("Формат: /givecar ID МОДЕЛЬ [причина]. Список моделей: /carmodels")
        return
    car = await _run(m, db, service.car_give, m.from_user.id, target, p[1], _reason(p, 2))
    if car:
        await m.answer(f"🚗 Выдан «{esc(car['model_name'])}» #{car['id']} (серия {car['serial']}"
                       + (f"/{car['limit_total']}" if car["limit_total"] else "") + f") игроку {target}.")
        await notify(m.bot, [(target, f"🎁 Вам выдан автомобиль «{car['model_name']}» #{car['id']}!")])


@router.message(Command("takecar"))
async def cmd_takecar(m: Message, db):
    p = _args(m)
    car_id = _int(p[0]) if p else None
    if car_id is None:
        await m.answer("Формат: /takecar НОМЕР_АВТО [ID_кому] [причина] — экземпляр не удаляется, а передаётся")
        return
    to = _int(p[1]) if len(p) > 1 else None
    car = await _run(m, db, service.car_take, m.from_user.id, car_id, to, _reason(p, 2 if to else 1))
    if car:
        await m.answer(f"Автомобиль #{car['id']} теперь у игрока {car['owner_id']}.")


@router.message(Command("carmodels"))
async def cmd_carmodels(m: Message, db):
    if not await _guard(m, db, "car.edit"):
        return
    rows = await db.read(lambda c: c.execute("SELECT * FROM car_models ORDER BY market_value").fetchall())
    await m.answer("🚗 <b>Модели</b>\n" + "\n".join(
        f"<code>{esc(r['id'])}</code> {esc(r['name'])} · {esc(r['rarity'])} · "
        f"{'∞' if r['limit_total'] is None else str(r['minted']) + '/' + str(r['limit_total'])}{'' if r['enabled'] else ' ⛔'}" for r in rows))


@router.message(Command("newcar"))
async def cmd_newcar(m: Message, db):
    parts = [x.strip() for x in (m.text or "").partition(" ")[2].split("|")]
    nums = [_int(parts[i]) for i in (4, 5, 6)] if len(parts) >= 7 else []
    if len(parts) < 7 or None in nums:
        await m.answer("Формат: /newcar id|Название|класс|редкость|цена_салона|рыночная|скорость|лимит(0=без лимита)")
        return
    limit = _int(parts[7]) if len(parts) > 7 and _int(parts[7]) else None
    ok = await _run(m, db, lambda conn, a, *x: service.car_model_create(conn, a, *x) or True, m.from_user.id,
                    parts[0], parts[1], parts[2], parts[3], nums[0], nums[1], nums[2], limit)
    if ok:
        await m.answer("Модель создана.")


@router.message(Command("carset"))
async def cmd_carset(m: Message, db):
    p = _args(m)
    if len(p) < 3:
        await m.answer("Формат: /carset модель поле значение (limit_total можно только увеличивать выше уже выпущенного)")
        return
    try:
        ok = await _run(m, db, lambda conn, a, i, f, v: service.car_model_edit(conn, a, i, f, v) or True, m.from_user.id, p[0], p[1], " ".join(p[2:]))
    except ValueError:
        await m.answer("Некорректное значение.")
        return
    if ok:
        await m.answer("Сохранено.")


# ---------- сведения о базе и восстановление (только владелец) ----------
_RESTORE = {}   # token -> (путь к проверенной копии, id владельца, время)
_RESTORE_TTL = 600


def _owner_only(event) -> bool:
    return event.from_user is not None and event.from_user.id in perms.OWNERS


def _fmt_summary(i) -> str:
    return f"игроков {i['players']} · денег {gshort(i['money'])} · предприятий {i['businesses']} · автомобилей {i['cars']} · схема v{i['schema']}"


@router.message(Command("dbinfo"))
async def cmd_dbinfo(m: Message, db, settings):
    if not await _guard(m, db, "backup"):
        return
    summary = await asyncio.to_thread(read_summary, db.path)
    first = db.meta_get("first_boot_at")
    ext = int(db.meta_get("last_external_backup") or 0)
    loc = int(db.meta_get("last_local_backup") or 0)
    local = list_backups(settings.backup_dir)
    here = os.path.dirname(os.path.abspath(db.path))
    near_code = any(os.path.exists(os.path.join(here, f)) for f in ("main.py", "guro_app.py"))
    lines = ["🗄 <b>База данных</b>", f"Файл: <code>{esc(db.path)}</code> · {summary['size'] // 1024} КБ", _fmt_summary(summary),
             f"Первый запуск этой базы: {_stamp(int(first)) if first else '—'}",
             f"Локальные копии: {len(local)} (папка <code>{esc(settings.backup_dir)}</code>) · последняя: {_stamp(loc)}",
             f"Внешняя копия в Telegram: {_stamp(ext) if ext else 'ещё не отправлялась'} (каждые {settings.backup_send_hours} ч)"]
    if near_code:
        lines.append("⚠️ Файл базы лежит рядом с кодом. Убедись, что обновление кода с GitHub не очищает эту папку: проверь, что игроки на месте после перезапуска. Локальные копии на том же сервере не защищают от потери диска — храни файлы, которые присылает бот.")
    if not ext:
        lines.append("⚠️ Внешних копий ещё нет — нажми /backup и сохрани файл.")
    await m.answer("\n".join(lines))


@router.message(Command("restoredb"))
async def cmd_restoredb(m: Message, db, settings):
    if not _owner_only(m):
        await m.answer("⛔ Восстановление базы доступно только владельцу.")
        return
    reply_msg = getattr(m, "reply_to_message", None)
    doc = getattr(reply_msg, "document", None) or getattr(m, "document", None)
    if doc is None:
        await m.answer("Ответь командой /restoredb на файл копии (.db или .db.gz), который присылал бот. Ничего не изменится, пока ты не подтвердишь.")
        return
    if getattr(doc, "file_size", 0) and doc.file_size > 20 * 1024 * 1024:
        await m.answer("Telegram не позволяет боту скачать файл больше 20 МБ. Восстанови копию на сервере командой: python scripts/restore_db.py ФАЙЛ")
        return
    work = tempfile.mkdtemp(prefix="guro-restore-")
    try:
        dest = os.path.join(work, "upload.bin")
        await m.bot.download(doc, destination=dest)
        path = dest
        if (getattr(doc, "file_name", "") or "").endswith(".gz"):
            path = await asyncio.to_thread(gunzip_to, dest, os.path.join(work, "upload.db"))
        info = await asyncio.to_thread(read_summary, path)
    except Exception as e:
        shutil.rmtree(work, ignore_errors=True)
        await m.answer(f"⚠️ Этот файл нельзя использовать: {esc(e)}")
        return
    cur = await asyncio.to_thread(read_summary, db.path)
    token = uuid.uuid4().hex[:12]
    _RESTORE[token] = (path, m.from_user.id, time.time(), work)
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Восстановить", callback_data=f"dbr:{token}")
    kb.button(text="↩️ Отмена", callback_data=f"dbx:{token}")
    kb.adjust(2)
    await m.answer("⚠️ <b>Восстановление базы</b>\n"
                   f"В файле: {_fmt_summary(info)}\nСейчас:  {_fmt_summary(cur)}\n{SEP}\n"
                   "Текущая база перед заменой сохраняется страховочной копией; при ошибке бот вернёт её сам. "
                   "Игроки, которых нет в файле, пропадут из игры.", reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("dbr:"))
async def cb_restore(c: CallbackQuery, db, settings):
    if not _owner_only(c):
        await alert(c, "⛔ Только владелец")
        return
    item = _RESTORE.pop(c.data.split(":", 1)[1], None)
    if item is None or item[1] != c.from_user.id or time.time() - item[2] > _RESTORE_TTL:
        await alert(c, "Подтверждение устарело или уже использовано.")
        return
    path, _, _, work = item
    try:
        info, safety = await asyncio.to_thread(db.restore_from, path, settings.backup_dir)
    except Exception as e:
        log.exception("Восстановление базы не удалось")
        await reply(c, f"⚠️ Восстановление не удалось, прежняя база возвращена: {esc(e)}", _kb([], back=None))
        return
    finally:
        shutil.rmtree(work, ignore_errors=True)
    await reply(c, f"✅ База восстановлена: {_fmt_summary(info)}\nСтраховочная копия прежней базы: <code>{esc(safety)}</code>", _kb([], back=None))


@router.callback_query(F.data.startswith("dbx:"))
async def cb_restore_cancel(c: CallbackQuery):
    item = _RESTORE.pop(c.data.split(":", 1)[1], None)
    if item:
        shutil.rmtree(item[3], ignore_errors=True)
    await reply(c, "Отменено. База не изменялась.", _kb([], back=None))


# ---------- активы (админ) ----------
@router.message(Command("giveasset"))
async def cmd_giveasset(m: Message, db):
    p = _args(m)
    target = _int(p[0]) if p else None
    if target is None or len(p) < 2:
        await m.answer("Формат: /giveasset ID ТИП [причина]. Типы: /assettypes")
        return
    a = await _run(m, db, service.asset_give, m.from_user.id, target, p[1], _reason(p, 2))
    if a:
        await m.answer(f"🏭 Выдан «{esc(a['type_name'])}» #{a['id']} (серия {a['serial']}" + (f"/{a['limit_total']}" if a["limit_total"] else "") + f") игроку {target}.")
        await notify(m.bot, [(target, f"🎁 Вам выдан актив «{a['type_name']}» #{a['id']}!")])


@router.message(Command("takeasset"))
async def cmd_takeasset(m: Message, db):
    p = _args(m)
    aid = _int(p[0]) if p else None
    if aid is None:
        await m.answer("Формат: /takeasset НОМЕР [ID_кому] [причина] — экземпляр не удаляется, а передаётся")
        return
    to = _int(p[1]) if len(p) > 1 else None
    a = await _run(m, db, service.asset_take, m.from_user.id, aid, to, _reason(p, 2 if to else 1))
    if a:
        await m.answer(f"Актив #{a['id']} теперь у игрока {a['owner_id']}.")


@router.message(Command("assettypes"))
async def cmd_assettypes(m: Message, db):
    if not await _guard(m, db, "asset.edit"):
        return
    rows = await db.read(lambda c: c.execute("SELECT * FROM asset_types ORDER BY price").fetchall())
    await m.answer("🏭 <b>Типы активов</b>\n" + "\n".join(
        f"<code>{esc(r['id'])}</code> {esc(r['name'])} · {esc(r['category'])} · {esc(r['rarity'])} · "
        f"{'∞' if r['limit_total'] is None else str(r['minted']) + '/' + str(r['limit_total'])}{'' if r['enabled'] else ' ⛔'}" for r in rows))


@router.message(Command("newasset"))
async def cmd_newasset(m: Message, db):
    parts = [x.strip() for x in (m.text or "").partition(" ")[2].split("|")]
    nums = [_int(parts[i]) for i in (3, 4, 5)] if len(parts) >= 6 else []
    if len(parts) < 6 or None in nums:
        await m.answer("Формат (доходный актив): /newasset id|Название|редкость|цена|содержание_в_час|доход_в_час|лимит(0=без)")
        return
    limit = _int(parts[6]) if len(parts) > 6 and _int(parts[6]) else None
    ok = await _run(m, db, lambda conn, a, *x: service.asset_type_create(conn, a, *x) or True, m.from_user.id, parts[0], parts[1], parts[2], nums[0], nums[1], nums[2], limit)
    if ok:
        await m.answer("Тип актива создан.")


@router.message(Command("assetset"))
async def cmd_assetset(m: Message, db):
    p = _args(m)
    if len(p) < 3:
        await m.answer("Формат: /assetset тип поле значение (лимит нельзя сделать меньше выпущенного)")
        return
    try:
        ok = await _run(m, db, lambda conn, a, i, f, v: service.asset_type_edit(conn, a, i, f, v) or True, m.from_user.id, p[0], p[1], " ".join(p[2:]))
    except ValueError:
        await m.answer("Некорректное значение.")
        return
    if ok:
        await m.answer("Сохранено.")
