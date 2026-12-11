from aiogram import F, Router
from aiogram.filters import Command

from guro_bot_common import fail, levelup_text, reply
from guro_bot_keyboards import back_kb, main_kb
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_inventory as inventory

router = Router()


@router.message(Command("inventory"))
@router.callback_query(F.data == "inventory")
async def inventory_screen(event, db):
    items = await db.read(inventory.list_items, event.from_user.id)
    lines = ["🎒 <b>Инвентарь</b>"]
    if items:
        lines += [f"• {esc(r['name'])}: ×{r['amount']}" for r in items]
    else:
        lines.append("Пока пусто. Попробуй сходить в шахту.")
    await reply(event, "\n".join(lines), back_kb(), image="inventory")


@router.message(Command("sell"))
@router.callback_query(F.data == "sell")
async def sell_screen(event, db):
    events = []
    try:
        total, sold = await db.tx(inventory.sell_ores, event.from_user.id, events=events)
    except GameError as e:
        await fail(event, str(e))
        return
    details = "\n".join(f"• {esc(i)} ×{n} — {money(s)}" for i, n, s in sold)
    await reply(event, f"📦 <b>Продажа завершена.</b>\n{details}\n\nПолучено: <b>{money(total)}</b>"
                + levelup_text(events), main_kb(), image="inventory")
