from aiogram import F, Router
from aiogram.types import CallbackQuery

from guro_bot_common import alert, show
from guro_bot_keyboards import back_kb, main_kb
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_inventory as inventory

router = Router()


@router.callback_query(F.data == "inventory")
async def cb_inventory(c: CallbackQuery, db):
    items = await db.read(inventory.list_items, c.from_user.id)
    lines = ["🎒 <b>Инвентарь</b>"]
    if items:
        lines += [f"• {esc(r['item'])}: ×{r['amount']}" for r in items]
    else:
        lines.append("Пока пусто. Попробуй сходить в шахту.")
    await show(c, "\n".join(lines), back_kb())
    await c.answer()


@router.callback_query(F.data == "sell")
async def cb_sell(c: CallbackQuery, db):
    try:
        total, sold = await db.tx(inventory.sell_ores, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    details = "\n".join(f"• {esc(i)} ×{n} — {money(s)}" for i, n, s in sold)
    await show(c, f"📦 <b>Продажа завершена.</b>\n{details}\n\nПолучено: <b>{money(total)}</b>", main_kb())
    await c.answer()
