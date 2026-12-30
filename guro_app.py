import asyncio
import logging
import os
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, ErrorEvent, FSInputFile, MenuButtonCommands

from guro_version import __version__
import guro_admin_service as service
from guro_bot_handlers_package import all_routers
from guro_bot_middlewares import EnsureUserMiddleware
from guro_boot import prepare
from guro_config import Settings, load_settings
from guro_db_package import Database
from guro_db_backup import backup_verified, gzip_copy, rotate
import guro_game_auction as auction
import guro_game_cars as cars
import guro_game_corps as corps
import guro_game_seasons as seasons
import guro_game_events as events
import guro_game_hall as hall
import guro_game_news as news
import guro_game_travel as travel

log = logging.getLogger("guro")


async def on_error(event: ErrorEvent, db=None) -> bool:
    log.exception("Необработанная ошибка в обработчике", exc_info=event.exception)
    if db is not None:
        try:
            await db.tx(service.record_error, type(event.exception).__name__, event.exception)
        except Exception:
            log.debug("Не удалось записать ошибку в error_log", exc_info=True)
    cq = event.update.callback_query
    try:
        if cq is not None:
            await cq.answer("⚠️ Что-то пошло не так. Попробуй ещё раз.", show_alert=True)
        elif event.update.message is not None:
            await event.update.message.answer("⚠️ Что-то пошло не так. Попробуй ещё раз.")
    except Exception:  # не даём ошибке обработчика ошибок убить бота
        log.debug("Не удалось уведомить пользователя об ошибке", exc_info=True)
    return True


async def health_server(db: Database, port: int):
    """Необязательный веб-сервер состояния (только если задан PORT/HEALTH_PORT). Ошибка запуска бота не останавливает."""
    try:
        from aiohttp import web
    except ImportError:
        log.warning("aiohttp не установлен — веб-сервер состояния не запущен")
        return None

    async def health(request):
        try:
            await db.read(lambda c: c.execute("SELECT 1").fetchone())
            return web.json_response({"status": "ok", "service": "GURO BUSINESS", "version": __version__})
        except Exception:
            return web.json_response({"status": "db_error"}, status=500)

    try:
        app = web.Application()
        app.router.add_get("/", health)
        app.router.add_get("/health", health)
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, host="0.0.0.0", port=port).start()
        log.info("Веб-сервер состояния: 0.0.0.0:%s", port)
        return runner
    except Exception:
        log.warning("Не удалось запустить веб-сервер на порту %s — продолжаю без него", port, exc_info=True)
        return None


async def make_and_send_backup(bot: Bot, db: Database, settings: Settings, reason: str) -> dict:
    """Проверенная копия → сжатие → отправка владельцам в Telegram (внешняя копия вне сервера)."""
    path, summary = await asyncio.to_thread(backup_verified, db.path, settings.backup_dir, "external")
    gz, sha = await asyncio.to_thread(gzip_copy, path)
    sent = 0
    size_mb = os.path.getsize(gz) / 1024 / 1024
    caption = (f"🗄 GURO BUSINESS · копия базы ({reason})\nИгроков: {summary['players']} · схема v{summary['schema']} · "
               f"{size_mb:.1f} МБ\nsha256: {sha[:16]}…\nХрани файл вне сервера. Восстановление: /restoredb ответом на этот файл.")
    for owner in settings.admin_ids:
        try:
            if size_mb > 49:
                await bot.send_message(owner, f"⚠️ Копия базы ({size_mb:.0f} МБ) больше лимита Telegram (50 МБ). Скачай её с сервера: {gz}")
            else:
                await bot.send_document(owner, FSInputFile(gz), caption=caption)
            sent += 1
        except Exception:
            log.warning("Не удалось отправить копию владельцу %s", owner, exc_info=True)
    await asyncio.to_thread(rotate, settings.backup_dir, "external", settings.backup_keep)
    try:
        os.remove(gz)
    except OSError:
        pass
    summary["sent"] = sent
    return summary


async def backup_loop(bot: Bot, db: Database, settings: Settings) -> None:
    """Локальная копия раз в сутки и внешняя (Telegram) раз в BACKUP_SEND_HOURS. Время последних копий хранится в БД."""
    await asyncio.sleep(120)
    while True:
        try:
            now = int(time.time())
            last_local = int(db.meta_get("last_local_backup") or 0)
            if now - last_local >= 24 * 3600:
                await asyncio.to_thread(backup_verified, db.path, settings.backup_dir, "daily")
                await asyncio.to_thread(rotate, settings.backup_dir, "daily", settings.backup_keep)
                db.meta_set("last_local_backup", now)
            last_ext = int(db.meta_get("last_external_backup") or 0)
            if settings.admin_ids and settings.backup_send_hours > 0 and now - last_ext >= settings.backup_send_hours * 3600:
                summary = await make_and_send_backup(bot, db, settings, "по расписанию")
                if summary["sent"]:
                    db.meta_set("last_external_backup", now)
        except Exception:
            log.exception("Ошибка резервного копирования")
        await asyncio.sleep(600)


COMMANDS = [
    ("me", "👤 Профиль"), ("auction", "🔨 Аукцион"), ("pay", "💸 Перевести деньги"), ("send", "🎁 Передать предмет"),
    ("transfers", "🧾 История переводов"), ("cars", "🚗 Автомобили"), ("assets", "🏭 Активы"), ("branches", "📍 Филиалы"), ("estate", "🏠 Недвижимость"), ("grid", "🔌 Энергосети"), ("energy", "⚡ Энергетика"), ("rep", "🛡 Репутация"), ("corp", "👥 Корпорация"), ("credits", "💎 Кредиты"), ("vipshop", "👑 VIP"), ("cases", "🎁 Кейсы"), ("ach", "🏅 Достижения"), ("museum", "🏺 Музей"), ("tasks", "📋 Задания"), ("season", "🍂 Сезон"), ("travel", "🚗 Поездки"), ("contracts", "📜 Контракты города"), ("path", "🧭 Путь к уважению"), ("deals", "⭐ Оценить сделки"), ("market", "🏪 Энергорынок"), ("events", "🎉 События"), ("news", "📰 Новости"), ("hall", "🏛 Зал славы"), ("mine", "⛏ Шахта"), ("sell", "📦 Продать руду"),
    ("inventory", "🎒 Инвентарь"), ("business", "🏪 Бизнес"), ("city", "🏙 Города"),
    ("bank", "🏦 Банк"), ("daily", "🎁 Ежедневный бонус"), ("top", "🏆 Рейтинги"),
    ("world", "📊 Статистика мира"), ("menu", "🌐 Главное меню"), ("help", "❓ Помощь"),
]


async def setup_commands(bot: Bot) -> None:
    try:
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in COMMANDS])
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:
        log.warning("Не удалось зарегистрировать меню команд", exc_info=True)


async def auction_loop(bot: Bot, db: Database) -> None:
    """Каждые 20 секунд завершает лоты, у которых вышло время, и рассылает уведомления."""
    while True:
        await asyncio.sleep(20)
        try:
            notes = await db.tx(auction.settle_due)
            for uid, text in notes:
                try:
                    await bot.send_message(uid, text)
                except Exception:
                    log.debug("Не удалось уведомить %s", uid, exc_info=True)
        except Exception:
            log.exception("Ошибка завершения аукционов")


async def world_loop(bot: Bot, db: Database) -> None:
    """Раз в 30 секунд: завершает события, фиксирует «первые» достижения, рассылает важные новости подписчикам."""
    while True:
        await asyncio.sleep(30)
        try:
            notes = await db.tx(events.settle_due)
            notes += await db.tx(travel.settle_due)
            notes += await db.tx(corps.settle_weekly)
            notes += await db.tx(seasons.settle_due)
            await db.tx(hall.refresh)
            for uid, text in notes:
                try:
                    await bot.send_message(uid, text)
                except Exception:
                    log.debug("Не удалось уведомить %s", uid, exc_info=True)
            pending = await db.read(news.unpushed, 2)
            if pending:
                subs = await db.read(news.subscribers)
                for item in pending:
                    for uid in subs:
                        try:
                            await bot.send_message(uid, f"📰 <b>{item['title']}</b>\n{item['body']}")
                        except Exception:
                            pass
                        await asyncio.sleep(0.05)      # лимит Telegram ~30 сообщений/сек
                    await db.tx(news.mark_pushed, item["id"])
        except Exception:
            log.exception("Ошибка мирового цикла")


async def main() -> None:
    settings = load_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.token:
        raise RuntimeError("Не задан BOT_TOKEN. Добавь его в переменные окружения (или в локальный .env).")
    if not settings.admin_ids:
        log.warning("ADMIN_IDS пуст: админ-команды и внешние копии отключены.")

    db, info = prepare(settings)          # миграции с копией перед ними; данные игроков не удаляются
    log.info("GURO BUSINESS %s запускается", __version__)

    bot = Bot(settings.token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(db=db, settings=settings)
    mw = EnsureUserMiddleware()
    dp.message.middleware(mw)
    dp.callback_query.middleware(mw)
    for router in all_routers():
        dp.include_router(router)
    dp.errors.register(on_error)

    runner = await health_server(db, settings.port) if settings.port else None
    tasks = [asyncio.create_task(backup_loop(bot, db, settings)), asyncio.create_task(auction_loop(bot, db)),
             asyncio.create_task(world_loop(bot, db))]
    try:
        await setup_commands(bot)
        if info.fresh_database:
            for owner in settings.admin_ids:
                try:
                    await bot.send_message(owner, "⚠️ GURO BUSINESS: создана НОВАЯ пустая база данных. Если раньше в игре были игроки — "
                                                  "данные не найдены. Не перезапускай бота и восстанови последнюю копию: /restoredb (ответом на файл копии).")
                except Exception:
                    log.warning("Не удалось предупредить владельца %s", owner)
        await dp.start_polling(bot)
    finally:
        for t in tasks:
            t.cancel()
        if runner is not None:
            await runner.cleanup()
        await bot.session.close()
        db.close()


def run() -> None:
    asyncio.run(main())
