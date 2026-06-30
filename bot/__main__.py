import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web

from . import runtime
from .config import settings
from .db.base import Session, init_db
from .handlers import captcha
from .handlers import user as user_handlers
from .handlers.manage import draw, giveaway_crud, menu, participants
from .middlewares import DbSessionMiddleware
from .web import create_app
from .services.scheduler import DrawScheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    await init_db()

    session = None
    if settings.proxy:
        session = AiohttpSession(proxy=settings.proxy)
        logger.info("Используется прокси: %s", settings.proxy)

    bot = Bot(
        token=settings.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    # Сессия БД на каждый апдейт
    dp.update.outer_middleware(DbSessionMiddleware(Session))

    # Планировщик автоподведения итогов
    scheduler = DrawScheduler(bot)
    dp["scheduler"] = scheduler

    # Роутеры: сначала управление розыгрышами, затем участие
    dp.include_router(menu.router)
    dp.include_router(giveaway_crud.router)
    dp.include_router(participants.router)
    dp.include_router(draw.router)
    dp.include_router(captcha.router)
    dp.include_router(user_handlers.router)

    scheduler.start()
    await scheduler.load_pending()

    me = await bot.get_me()
    runtime.set_bot_username(me.username)
    logger.info("Бот @%s запущен.", me.username)

    # Веб-сервис боевой капчи (SmartCaptcha + Mini App) — только если заданы ключи
    web_runner = None
    if settings.captcha_enabled:
        web_app = create_app(bot, scheduler)
        web_runner = web.AppRunner(web_app)
        await web_runner.setup()
        site = web.TCPSite(web_runner, settings.web_host, settings.web_port)
        await site.start()
        logger.info(
            "Веб-сервис SmartCaptcha слушает %s:%s (Mini App: %s)",
            settings.web_host,
            settings.web_port,
            settings.webapp_url or "URL не задан",
        )
    else:
        logger.info("SmartCaptcha не настроена — капча в режиме математической задачи")

    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot)
    finally:
        if web_runner is not None:
            await web_runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Остановлено.")
