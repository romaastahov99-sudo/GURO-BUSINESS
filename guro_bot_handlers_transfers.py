from datetime import datetime

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from guro_bot_common import notify
from guro_errors import GameError
from guro_fmt import clip, esc, fmt_date, money, parse_amount
import guro_game_players as players
import guro_game_transfers as transfers

router = Router()
HELP = ("💸 <b>Переводы</b>\nОтветь на сообщение игрока и напиши:\n"
        "/pay 1000 — перевести деньги (поддерживается 1k, 2.5m)\n"
        "/send Золото 3 — передать предмет\n"
        "Без ответа: /pay ID 1000, /pay @username 1000, /send ID Золото 3\n"
        "История: /transfers")


def _name(u) -> str:
    return clip(u["first_name"] or u["username"] or "Игрок", 20)


def _key(m: Message, kind: str):
    chat = getattr(m, "chat", None)
    mid = getattr(m, "message_id", None)
    return f"{kind}:{chat.id}:{mid}" if chat is not None and mid is not None else None


async def _target(m: Message, db, token):
    """Получатель: автор сообщения, на которое ответили, либо ID / @username. Возвращает (id, токен остаётся?)."""
    reply = getattr(m, "reply_to_message", None)
    if reply is not None and getattr(reply, "from_user", None) is not None and not reply.from_user.is_bot:
        return reply.from_user.id
    if token is None:
        return None
    if token.isdigit():
        return int(token)
    if token.startswith("@"):
        row = await db.read(players.find_by_username, token)
        return row["user_id"] if row else None
    return None


async def _notify_receiver(m: Message, to_id: int, text: str) -> None:
    chat = getattr(m, "chat", None)
    if chat is None or getattr(chat, "type", "private") == "private":
        await notify(m.bot, [(to_id, text)])


@router.message(Command("pay"))
async def cmd_pay(m: Message, db):
    parts = (m.text or "").split()[1:]
    reply = getattr(m, "reply_to_message", None)
    amount_token = parts[0] if (reply is not None and parts) else (parts[1] if len(parts) >= 2 else None)
    amount = parse_amount(amount_token) if amount_token else None
    target = await _target(m, db, parts[0] if parts else None)
    if amount is None or target is None:
        await m.answer(HELP)
        return
    try:
        res = await db.tx(transfers.send_money, m.from_user.id, target, amount, _key(m, "pay"))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    if res is None:
        return  # повторная обработка того же сообщения — ничего не делаем
    sender = await db.read(players.get_user, m.from_user.id)
    receiver = await db.read(players.get_user, target)
    fee = f" (комиссия {money(res['fee'])})" if res["fee"] else ""
    text = f"💸 <b>{esc(_name(sender))}</b> перевёл <b>{esc(_name(receiver))}</b> {money(res['amount'])}{fee}"
    await m.answer(text)
    await _notify_receiver(m, target, f"💸 {esc(_name(sender))} перевёл вам {money(res['amount'])}.")


@router.message(Command("send"))
async def cmd_send(m: Message, db):
    parts = (m.text or "").split()[1:]
    reply = getattr(m, "reply_to_message", None)
    target_token = None
    if reply is None and parts:
        target_token, parts = parts[0], parts[1:]
    qty = int(parts[-1]) if parts and parts[-1].isdigit() else None
    item_token = " ".join(parts[:-1]) if qty is not None else ""
    target = await _target(m, db, target_token)
    if qty is None or not item_token or target is None:
        await m.answer(HELP)
        return
    try:
        res = await db.tx(transfers.send_item, m.from_user.id, target, item_token, qty, _key(m, "send"))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    if res is None:
        return
    sender = await db.read(players.get_user, m.from_user.id)
    receiver = await db.read(players.get_user, target)
    await m.answer(f"🎁 <b>{esc(_name(sender))}</b> передал <b>{esc(_name(receiver))}</b>: {esc(res['item']['name'])} × {res['amount']}")
    await _notify_receiver(m, target, f"🎁 {esc(_name(sender))} передал вам {esc(res['item']['name'])} × {res['amount']}.")


@router.message(Command("transfers"))
async def cmd_transfers(m: Message, db):
    rows = await db.read(transfers.history, m.from_user.id, 10)
    lines = ["🧾 <b>Последние переводы</b>"]
    for r in rows:
        out = r["from_id"] == m.from_user.id
        what = money(r["amount"]) if r["kind"] == "money" else f"{esc(r['item_name'] or r['item_id'])} × {r['amount']}"
        who = esc(clip((r["to_name"] if out else r["from_name"]) or "игрок", 18))
        lines.append(f"{'➡️' if out else '⬅️'} {fmt_date(datetime.fromtimestamp(r['created_at']).isoformat())} · {who}: {what}"
                     + (f" (комиссия {money(r['fee'])})" if out and r["fee"] else ""))
    if not rows:
        lines.append("Пока нет.")
    lines.append("\n" + HELP.split("\n", 1)[1].split("\n")[0])
    await m.answer("\n".join(lines))
