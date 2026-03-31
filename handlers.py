"""
Telegram-обработчики (aiogram 3.x).

Команды:
  /start  — приветствие
  /update — принудительное обновление базы

Текстовые сообщения:
  Любой текст воспринимается как поисковый запрос →
  возвращает 5 наиболее релевантных новостей.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import Message

from config import settings
from database import get_total_count
from parser import NewsParser
from vector_store import VectorStore

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Форматирование
# ─────────────────────────────────────────────────────────────────────────────

def _format_results(pairs) -> str:
    """Собирает итоговое сообщение из списка (Article, score)."""
    if not pairs:
        return "😔 По вашему запросу ничего не найдено. Попробуйте другую формулировку."

    lines = ["🔍 <b>Результаты поиска:</b>\n"]
    for i, (article, score) in enumerate(pairs, start=1):
        # Превью описания
        desc = article.description
        if len(desc) > settings.MAX_DESCRIPTION_LEN:
            desc = desc[: settings.MAX_DESCRIPTION_LEN].rsplit(" ", 1)[0] + "…"

        # Дата
        pub = article.published_at
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=timezone.utc)
        date_str = pub.strftime("%d.%m.%Y %H:%M")

        # Источник
        source_tag = f"  <i>{article.source}</i>" if article.source else ""

        lines.append(
            f"<b>{i}. {article.title}</b>{source_tag}\n"
            f"{desc}\n"
            f"🕒 {date_str}   📊 {score:.2f}\n"
            f'<a href="{article.url}">Читать далее →</a>'
        )

    return "\n\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Роутер и обработчики
# ─────────────────────────────────────────────────────────────────────────────

def register_handlers(dp: Dispatcher, parser: NewsParser, store: VectorStore) -> None:
    router = Router()

    # ── /start ────────────────────────────────────────────────────────────────
    @router.message(Command("start"))
    async def cmd_start(message: Message) -> None:
        total = await get_total_count()
        feeds_list = "\n".join(f"  • {url}" for url in settings.RSS_FEEDS)
        text = (
            "👋 <b>Привет! Я — умный новостной агрегатор.</b>\n\n"
            "Я слежу за свежими новостями и умею искать статьи по смыслу, "
            "а не просто по ключевым словам.\n\n"
            "<b>Как пользоваться:</b>\n"
            "  • Напишите любой вопрос или тему — я найду подходящие новости.\n"
            "  • /update — принудительно обновить базу прямо сейчас.\n\n"
            f"<b>Подключённые источники:</b>\n{feeds_list}\n\n"
            f"📰 В базе сейчас: <b>{total}</b> статей.\n"
            f"🔄 Автообновление: каждые <b>{settings.UPDATE_INTERVAL_MINUTES}</b> мин."
        )
        await message.answer(text)

    # ── /update ───────────────────────────────────────────────────────────────
    @router.message(Command("update"))
    async def cmd_update(message: Message) -> None:
        await message.answer("⏳ Запускаю обновление новостей, подождите…")
        try:
            articles = await parser.fetch_all()
            added = await store.add_articles(articles)
            total = await get_total_count()
            await message.answer(
                f"✅ Обновление завершено!\n"
                f"  • Добавлено новых статей: <b>{added}</b>\n"
                f"  • Всего в базе: <b>{total}</b>"
            )
        except Exception as exc:
            logger.exception("Ошибка при ручном обновлении: %s", exc)
            await message.answer(
                "❌ Ошибка при обновлении. Возможно, один из источников недоступен.\n"
                f"Подробности: <code>{exc}</code>"
            )

    # ── Поиск по тексту ───────────────────────────────────────────────────────
    @router.message(F.text)
    async def handle_search(message: Message) -> None:
        query = message.text.strip()
        if len(query) < 2:
            await message.answer("❓ Пожалуйста, введите более развёрнутый запрос.")
            return

        if store.count() == 0:
            await message.answer(
                "📭 База новостей пуста. Используйте /update для загрузки."
            )
            return

        await message.answer("🔎 Ищу похожие новости…")
        try:
            pairs = await store.search(query, top_k=settings.TOP_K)
            await message.answer(
                _format_results(pairs),
                disable_web_page_preview=True,
            )
        except Exception as exc:
            logger.exception("Ошибка поиска: %s", exc)
            await message.answer(
                "❌ Произошла ошибка при поиске. Попробуйте позже.\n"
                f"Подробности: <code>{exc}</code>"
            )

    dp.include_router(router)
