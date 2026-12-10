import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, ErrorEvent, MenuButtonCommands
from aiohttp import web

from guro_version import __version__
from guro_bot_handlers_package import all_routers
from guro_bot_middlewares import EnsureUserMiddleware
import guro_admin_perms as perms
import guro_admin_service as service
from guro_config import Settings, is_on_mounted_volume, load_settings
import guro_game_auction as auction
import guro_game_cars as cars
import guro_game_catalog as catalog
import guro_game_events as events
import guro_game_hall as hall
import guro_game_news as news
from guro_db_package import Database
from guro_db_backup import backup_file, rotate
from guro_db_migrations import migrate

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


async def health_server(db: Database, port: int) -> web.AppRunner:
    async def health(request):
        try:
            await db.read(lambda c: c.execute("SELECT 1").fetchone())
            return web.json_response({"status": "ok", "service": "GURO BUSINESS", "version": __version__})
        except Exception:
            return web.json_response({"status": "db_error"}, status=500)

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, host="0.0.0.0", port=port).start()
    log.info("Health server: 0.0.0.0:%s", port)
    return runner


async def backup_loop(settings: Settings) -> None:
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            await asyncio.to_thread(backup_file, settings.db_path, settings.backup_dir, "daily")
            await asyncio.to_thread(rotate, settings.backup_dir, "daily", settings.backup_keep)
        except Exception:
            log.exception("Ежедневная резервная копия не создана")


COMMANDS = [
    ("me", "👤 Профиль"), ("auction", "🔨 Аукцион"), ("pay", "💸 Перевести деньги"), ("send", "🎁 Передать предмет"),
    ("transfers", "🧾 История переводов"), ("cars", "🚗 Автомобили"), ("events", "🎉 События"), ("news", "📰 Новости"), ("hall", "🏛 Зал славы"), ("mine", "⛏ Шахта"), ("sell", "📦 Продать руду"),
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


async def warn_if_ephemeral(bot: Bot, settings: Settings) -> None:
    if not settings.on_render or is_on_mounted_volume(settings.db_path):
        return
    msg = ("⚠️ GURO BUSINESS: база данных лежит на временном диске Render "
           f"({settings.db_path}). При перезапуске/новом деплое данные игроков будут ПОТЕРЯНЫ. "
           "Подключи Render Disk и задай DB_PATH=/var/data/guro_business.db (см. README_RU.md).")
    log.critical(msg)
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(admin_id, msg)
        except Exception:
            log.warning("Не удалось отправить предупреждение админу %s", admin_id)


async def main() -> None:
    settings = load_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.token:
        raise RuntimeError("Не задан BOT_TOKEN. Добавь его в Environment Variables (или в локальный .env).")
    if not settings.admin_ids:
        log.warning("ADMIN_IDS пуст: админ-команды отключены.")

    # 1) резервная копия + миграции, 2) только потом открываем рабочее соединение
    version = migrate(settings.db_path, settings.backup_dir, settings.backup_keep)
    db = Database(settings.db_path)
    db.open()
    perms.configure(settings.admin_ids)
    db.tx_sync(catalog.seed)
    db.tx_sync(cars.seed)
    count = db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    log.info("GURO BUSINESS %s · схема БД v%s · игроков в базе: %s · файл: %s",
             __version__, version, count, settings.db_path)

    bot = Bot(settings.token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(db=db, settings=settings)
    mw = EnsureUserMiddleware()
    dp.message.middleware(mw)
    dp.callback_query.middleware(mw)
    for router in all_routers():
        dp.include_router(router)
    dp.errors.register(on_error)

    runner = await health_server(db, settings.port)
    task = asyncio.create_task(backup_loop(settings))
    task2 = asyncio.create_task(auction_loop(bot, db))
    task3 = asyncio.create_task(world_loop(bot, db))
    try:
        await setup_commands(bot)
        await warn_if_ephemeral(bot, settings)
        await dp.start_polling(bot)
    finally:
        task.cancel()
        task2.cancel()
        task3.cancel()
        await runner.cleanup()
        await bot.session.close()
        db.close()


def run() -> None:
    asyncio.run(main())
