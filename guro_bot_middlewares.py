import time

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery

import guro_admin_perms as perms
from guro_fmt import esc
import guro_game_players as players


def _block_text(block) -> str:
    until = "навсегда" if block["expires_at"] is None else "до " + time.strftime("%d.%m.%Y %H:%M", time.localtime(block["expires_at"]))
    kind = "заблокирован" if block["kind"] == "ban" else "заморожен"
    return f"⛔ Аккаунт {kind} {until}.\nПричина: {esc(block['reason'])}\nЕсли это ошибка — обратись к администрации."


class EnsureUserMiddleware(BaseMiddleware):
    """Регистрирует игрока, отмечает активность и не пускает заблокированных/замороженных."""

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        db = data.get("db")
        data["is_new"] = False
        if user is not None and not user.is_bot and db is not None:
            is_new, block = await db.tx(players.on_update, user.id, user.username or "", user.first_name or "")
            data["is_new"] = is_new
            if block is not None and user.id not in perms.OWNERS:
                text = _block_text(block)
                if isinstance(event, CallbackQuery):
                    await event.answer(text[:190], show_alert=True)
                else:
                    await event.answer(text)
                return None
        return await handler(event, data)
