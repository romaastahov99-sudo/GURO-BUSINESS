import asyncio
import logging
import tempfile

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import FSInputFile, Message

from guro_db_backup import backup_file
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_admin as admin_svc
import guro_game_economy as economy

router = Router()
log = logging.getLogger(__name__)


def _is_admin(m: Message, settings) -> bool:
    return m.from_user is not None and m.from_user.id in settings.admin_ids


def _args(m: Message):
    return (m.text or "").split()[1:]


def _int(s: str):
    try:
        return int(s)
    except ValueError:
        return None


@router.message(Command("admin"))
async def admin_panel(m: Message, settings):
    if not _is_admin(m, settings):
        await m.answer("⛔ Эта команда доступна только администратору.")
        return
    await m.answer(
        "🛠 <b>Панель администратора</b>\n"
        "/grant ID СУММА — выдать (или забрать, если минус) валюту\n"
        "/vip ID — выдать VIP\n"
        "/ore ID РЕСУРС КОЛИЧЕСТВО — выдать руду\n"
        "/player ID — карточка игрока\n"
        "/backup — прислать копию базы данных\n"
        "/world — статистика мира"
    )


@router.message(Command("grant"))
async def admin_grant(m: Message, db, settings):
    if not _is_admin(m, settings):
        return
    p = _args(m)
    target, amount = (_int(p[0]), _int(p[1])) if len(p) == 2 else (None, None)
    if target is None or amount is None:
        await m.answer("Формат: /grant ID СУММА")
        return
    try:
        delta = await db.tx(admin_svc.grant, m.from_user.id, target, amount)
    except GameError as e:
        await m.answer(esc(e))
        return
    await m.answer(f"Готово: баланс игрока {target} изменён на {money(delta)}.")


@router.message(Command("vip"))
async def admin_vip(m: Message, db, settings):
    if not _is_admin(m, settings):
        return
    p = _args(m)
    target = _int(p[0]) if len(p) == 1 else None
    if target is None:
        await m.answer("Формат: /vip ID")
        return
    try:
        await db.tx(admin_svc.set_vip, m.from_user.id, target)
    except GameError as e:
        await m.answer(esc(e))
        return
    await m.answer("VIP выдан.")


@router.message(Command("ore"))
async def admin_ore(m: Message, db, settings):
    if not _is_admin(m, settings):
        return
    p = _args(m)
    target, qty = (_int(p[0]), _int(p[2])) if len(p) == 3 else (None, None)
    if target is None or qty is None:
        await m.answer("Формат: /ore ID Уголь|Железо|Золото|Алмаз КОЛИЧЕСТВО")
        return
    try:
        delta = await db.tx(admin_svc.give_ore, m.from_user.id, target, p[1], qty)
    except GameError as e:
        await m.answer(esc(e))
        return
    await m.answer(f"Ресурс изменён на {delta}.")


@router.message(Command("player"))
async def admin_player(m: Message, db, settings):
    if not _is_admin(m, settings):
        return
    p = _args(m)
    target = _int(p[0]) if len(p) == 1 else None
    if target is None:
        await m.answer("Формат: /player ID")
        return
    u = await db.read(economy.get_user, target)
    if u is None:
        await m.answer("Игрок не найден.")
        return
    await m.answer(
        f"👤 {esc(u['first_name'] or '—')} (@{esc(u['username'] or '—')})\n"
        f"ID: <code>{u['user_id']}</code> · ур. {u['level']} · XP {u['xp']}\n"
        f"Наличные: {money(u['balance'])} · Банк: {money(u['bank'])}\n"
        f"Город: {esc(u['city'])} · VIP: {'да' if u['vip'] else 'нет'}"
    )


@router.message(Command("backup"))
async def admin_backup(m: Message, db, settings):
    if not _is_admin(m, settings):
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = await asyncio.to_thread(backup_file, db.path, tmp, "manual")
        await m.answer_document(FSInputFile(path), caption="🗄 Копия базы данных GURO BUSINESS. Храни в безопасном месте.")
