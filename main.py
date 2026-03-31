"""
Точка входа — запускает бота и планировщик фоновых задач.
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import settings
from database import init_db
from vector_store import VectorStore
from parser import NewsParser
from handlers import register_handlers

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def scheduled_update(parser: NewsParser, store: VectorStore) -> None:
    """Задача планировщика: парсинг + индексация каждые N минут."""
    logger.info("Плановое обновление новостей…")
    try:
        articles = await parser.fetch_all()
        added = await store.add_articles(articles)
        logger.info("Плановое обновление завершено: добавлено %d новых статей.", added)
    except Exception as exc:
        logger.error("Ошибка при плановом обновлении: %s", exc)


async def main() -> None:
    # ── инициализация БД ──────────────────────────────────────────────────────
    await init_db()

    # ── компоненты ────────────────────────────────────────────────────────────
    store = VectorStore()
    parser = NewsParser(settings.RSS_FEEDS)

    # ── первый запуск парсинга ────────────────────────────────────────────────
    logger.info("Первоначальное наполнение базы новостей…")
    try:
        articles = await parser.fetch_all()
        added = await store.add_articles(articles)
        logger.info("Загружено %d новых статей.", added)
    except Exception as exc:
        logger.error("Первоначальный парсинг завершился с ошибкой: %s", exc)

    # ── планировщик ───────────────────────────────────────────────────────────
    scheduler = AsyncIOScheduler(timezone="Europe/Moscow")
    scheduler.add_job(
        scheduled_update,
        trigger="interval",
        minutes=settings.UPDATE_INTERVAL_MINUTES,
        args=[parser, store],
    )
    scheduler.start()

    # ── бот ───────────────────────────────────────────────────────────────────
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    register_handlers(dp, parser, store)

    logger.info("Бот запущен.")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
