from aiogram import BaseMiddleware

import guro_game_players as players


class EnsureUserMiddleware(BaseMiddleware):
    """Регистрирует игрока при любом действии: «Профиль не найден» больше не возникает."""

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        db = data.get("db")
        data["is_new"] = False
        if user is not None and not user.is_bot and db is not None:
            data["is_new"] = await db.tx(
                players.ensure_user, user.id, user.username or "", user.first_name or ""
            )
        return await handler(event, data)
