"""
Модуль парсинга RSS-лент.

Использует feedparser для разбора RSS/Atom и BeautifulSoup4
для очистки HTML-тегов из описаний.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List

import feedparser
from bs4 import BeautifulSoup

from database import Article

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Вспомогательные функции
# ─────────────────────────────────────────────────────────────────────────────

def _strip_html(raw: str) -> str:
    """Удаляет HTML-теги и нормализует пробелы."""
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(separator=" ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _parse_date(entry: feedparser.FeedParserDict) -> datetime:
    """
    Пробует извлечь дату публикации из разных полей записи feedparser.
    Возвращает текущее время UTC, если дата не распознана.
    """
    # published_parsed — кортеж time.struct_time уже в UTC
    if hasattr(entry, "published_parsed") and entry.published_parsed:
        try:
            return datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
        except Exception:
            pass

    # published — строка RFC 2822
    if hasattr(entry, "published") and entry.published:
        try:
            return parsedate_to_datetime(entry.published).astimezone(timezone.utc)
        except Exception:
            pass

    # updated_parsed
    if hasattr(entry, "updated_parsed") and entry.updated_parsed:
        try:
            return datetime(*entry.updated_parsed[:6], tzinfo=timezone.utc)
        except Exception:
            pass

    return datetime.now(tz=timezone.utc)


def _source_name(feed_url: str, feed: feedparser.FeedParserDict) -> str:
    """Определяет читаемое название источника."""
    title = getattr(feed.feed, "title", "")
    if title:
        return _strip_html(title)
    # Запасной вариант — домен из URL
    match = re.search(r"https?://(?:www\.)?([^/]+)", feed_url)
    return match.group(1) if match else feed_url


# ─────────────────────────────────────────────────────────────────────────────
# Основной класс
# ─────────────────────────────────────────────────────────────────────────────

class NewsParser:
    """Асинхронный парсер RSS-лент."""

    def __init__(self, feed_urls: List[str]) -> None:
        self._urls = feed_urls

    # ── публичный API ─────────────────────────────────────────────────────────

    async def fetch_all(self) -> List[Article]:
        """Обходит все ленты параллельно и возвращает объединённый список статей."""
        tasks = [self._fetch_one(url) for url in self._urls]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        articles: List[Article] = []
        for url, result in zip(self._urls, results):
            if isinstance(result, Exception):
                logger.error("Ошибка парсинга %s: %s", url, result)
            else:
                articles.extend(result)

        logger.info("Всего получено %d статей из %d лент.", len(articles), len(self._urls))
        return articles

    # ── внутренние методы ─────────────────────────────────────────────────────

    async def _fetch_one(self, url: str) -> List[Article]:
        """Загружает и разбирает одну RSS-ленту (в потоке-пуле)."""
        loop = asyncio.get_running_loop()
        # feedparser — синхронный, запускаем в executor
        feed = await loop.run_in_executor(None, feedparser.parse, url)

        if feed.bozo and not feed.entries:
            # bozo=True означает ошибку разбора; если записей нет — пропускаем
            raise RuntimeError(
                f"feedparser не смог разобрать ленту ({feed.bozo_exception})"
            )

        source = _source_name(url, feed)
        articles: List[Article] = []

        for entry in feed.entries:
            link = getattr(entry, "link", "") or getattr(entry, "id", "")
            if not link:
                continue

            title = _strip_html(getattr(entry, "title", "Без заголовка"))

            # Описание: summary > content > пусто
            raw_desc = ""
            if hasattr(entry, "summary"):
                raw_desc = entry.summary
            elif hasattr(entry, "content") and entry.content:
                raw_desc = entry.content[0].get("value", "")
            description = _strip_html(raw_desc)

            articles.append(
                Article(
                    title=title,
                    description=description,
                    url=link,
                    published_at=_parse_date(entry),
                    source=source,
                )
            )

        logger.debug("Лента %s: %d записей.", url, len(articles))
        return articles
