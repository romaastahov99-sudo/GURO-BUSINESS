"""Общие помощники Telegram-слоя: экраны с картинкой и без неё."""
import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InputMediaPhoto, Message

from guro_fmt import esc, money
import guro_bot_media as media

log = logging.getLogger(__name__)
CAPTION_LIMIT = 1024  # лимит Telegram на подпись к фото


async def _delete(msg) -> None:
    try:
        await msg.delete()
    except Exception:
        log.debug("Не удалось удалить старое сообщение", exc_info=True)


async def _send_photo(msg: Message, key: str, text: str, kb) -> bool:
    """Отправляет карточку-фото. False — не получилось (тогда шлём обычный текст)."""
    for source in (media.photo(key), media.file_photo(key)):
        if source is None:
            continue
        try:
            sent = await msg.answer_photo(source, caption=text, reply_markup=kb, parse_mode="HTML")
            media.remember(key, sent)
            return True
        except TelegramBadRequest as e:
            log.info("Фото %s не отправилось (%s)", key, e)
            media.forget(key)
    return False


async def _edit_text(msg: Message, text: str, kb) -> None:
    try:
        await msg.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "message is not modified" in str(e):
            return
        log.info("edit_text не удался (%s), отправляю новое сообщение", e)
        await msg.answer(text, reply_markup=kb)


async def render(event, text: str, kb=None, image=None) -> None:
    """Показывает экран. Кнопка редактирует текущее сообщение (текст или фото), команда шлёт новое.
    Картинка используется, только если подпись помещается в лимит Telegram."""
    key = image if (image and len(text) <= CAPTION_LIMIT and media.has(image)) else None
    if isinstance(event, CallbackQuery):
        msg = event.message
        if not isinstance(msg, Message):
            await event.bot.send_message(event.from_user.id, text, reply_markup=kb)
            return
        has_photo = bool(getattr(msg, "photo", None))
        if key and has_photo:
            try:
                res = await msg.edit_media(
                    InputMediaPhoto(media=media.photo(key), caption=text, parse_mode="HTML"), reply_markup=kb
                )
                if isinstance(res, Message):
                    media.remember(key, res)
                return
            except TelegramBadRequest as e:
                if "message is not modified" in str(e):
                    return
                log.info("edit_media не удался (%s), заменяю сообщение", e)
                media.forget(key)
        if key:
            await _delete(msg)
            if not await _send_photo(msg, key, text, kb):
                await msg.answer(text, reply_markup=kb)
            return
        if has_photo:
            await _delete(msg)
            await msg.answer(text, reply_markup=kb)
            return
        await _edit_text(msg, text, kb)
        return
    if key and await _send_photo(event, key, text, kb):
        return
    await event.answer(text, reply_markup=kb)


async def show(c: CallbackQuery, text: str, kb=None, image=None) -> None:
    await render(c, text, kb, image)


async def alert(c: CallbackQuery, text: str) -> None:
    await c.answer(text, show_alert=True)


async def reply(event, text: str, kb=None, image=None) -> None:
    """render + подтверждение нажатия кнопки."""
    await render(event, text, kb, image)
    if isinstance(event, CallbackQuery):
        await event.answer()


async def fail(event, text: str) -> None:
    if isinstance(event, CallbackQuery):
        await alert(event, text)
    else:
        await event.answer(f"⚠️ {esc(text)}")


async def notify(bot, notes) -> None:
    """Рассылка уведомлений (user_id, текст). Ошибки доставки не мешают игре."""
    for uid, text in notes:
        try:
            await bot.send_message(uid, text)
        except Exception:
            log.debug("Не удалось отправить уведомление %s", uid, exc_info=True)


def levelup_text(events) -> str:
    if not events:
        return ""
    last = events[-1]
    reward = sum(e.reward for e in events)
    return f"\n\n🎉 <b>Новый уровень: {last.new}!</b> · {esc(last.title)}\nНаграда: +{money(reward)}"
