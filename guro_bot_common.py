"""Общие помощники Telegram-слоя."""
import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

log = logging.getLogger(__name__)


async def show(c: CallbackQuery, text: str, kb=None) -> None:
    """Обновляет сообщение с кнопкой. Не падает на «message is not modified»."""
    msg = c.message
    if isinstance(msg, Message):
        try:
            await msg.edit_text(text, reply_markup=kb)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
            log.info("edit_text не удался (%s), отправляю новое сообщение", e)
            await msg.answer(text, reply_markup=kb)
            return
    await c.bot.send_message(c.from_user.id, text, reply_markup=kb)


async def alert(c: CallbackQuery, text: str) -> None:
    await c.answer(text, show_alert=True)
