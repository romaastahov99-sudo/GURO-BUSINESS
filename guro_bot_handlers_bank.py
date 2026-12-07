from aiogram import F, Router
from aiogram.types import CallbackQuery

from guro_bot_common import alert, show
from guro_bot_keyboards import bank_kb
from guro_errors import GameError
from guro_fmt import money
import guro_game_bank as bank
import guro_game_economy as economy
from guro_game_data import BANK_DEPOSIT_STEPS, BANK_WITHDRAW_STEPS

router = Router()


async def _render(c: CallbackQuery, db):
    u = await db.read(economy.require_user, c.from_user.id)
    await show(
        c,
        f"🏦 <b>Банк GURO</b>\nНаличные: {money(u['balance'])}\nНа счету: {money(u['bank'])}\n\n"
        "Пока доступны операции фиксированными суммами.",
        bank_kb(),
    )


@router.callback_query(F.data == "bank")
async def cb_bank(c: CallbackQuery, db):
    await _render(c, db)
    await c.answer()


@router.callback_query(F.data.startswith(("deposit:", "withdraw:")))
async def cb_bank_op(c: CallbackQuery, db):
    op, _, raw = c.data.partition(":")
    amount = int(raw) if raw.isdigit() else 0
    allowed = BANK_DEPOSIT_STEPS if op == "deposit" else BANK_WITHDRAW_STEPS
    if amount not in allowed:
        await alert(c, "Некорректная сумма")
        return
    try:
        await db.tx(bank.deposit if op == "deposit" else bank.withdraw, c.from_user.id, amount)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Операция выполнена")
    await _render(c, db)
