"""
Слой доступа к данным — SQLite через aiosqlite.

Таблица `articles` хранит метаданные новостей.
Дублирование определяется по полю `url` (UNIQUE-индекс).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

import aiosqlite

from config import settings

logger = logging.getLogger(__name__)

DB_PATH = settings.SQLITE_PATH


# ─────────────────────────────────────────────────────────────────────────────
# Модель данных
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Article:
    """Одна новостная статья."""
    title: str
    description: str
    url: str
    published_at: datetime
    source: str = ""
    db_id: Optional[int] = None


# ─────────────────────────────────────────────────────────────────────────────
# Схема
# ─────────────────────────────────────────────────────────────────────────────

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS articles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT    NOT NULL,
    description  TEXT    NOT NULL DEFAULT '',
    url          TEXT    NOT NULL UNIQUE,
    published_at TEXT    NOT NULL,
    source       TEXT    NOT NULL DEFAULT '',
    indexed_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_articles_url ON articles(url);
"""


async def init_db() -> None:
    """Создаёт таблицы, если они ещё не существуют."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(_CREATE_TABLE)
        await db.execute(_CREATE_INDEX)
        await db.commit()
    logger.info("SQLite готов: %s", DB_PATH)


# ─────────────────────────────────────────────────────────────────────────────
# CRUD
# ─────────────────────────────────────────────────────────────────────────────

async def url_exists(url: str) -> bool:
    """Проверяет, есть ли статья с таким URL в базе."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT 1 FROM articles WHERE url = ? LIMIT 1", (url,)
        ) as cursor:
            row = await cursor.fetchone()
    return row is not None


async def insert_article(article: Article) -> Optional[int]:
    """
    Вставляет статью в БД.
    Возвращает row-id при успехе, None если дубликат.
    """
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                """
                INSERT INTO articles (title, description, url, published_at, source)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    article.title,
                    article.description,
                    article.url,
                    article.published_at.isoformat(),
                    article.source,
                ),
            )
            await db.commit()
            return cursor.lastrowid
    except aiosqlite.IntegrityError:
        # UNIQUE-нарушение — дубликат
        return None


async def get_articles_by_ids(ids: List[int]) -> List[Article]:
    """Возвращает статьи по списку db_id, сохраняя порядок."""
    if not ids:
        return []
    placeholders = ",".join("?" * len(ids))
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"SELECT * FROM articles WHERE id IN ({placeholders})", ids
        ) as cursor:
            rows = await cursor.fetchall()

    # Восстанавливаем порядок из списка ids
    by_id = {
        row["id"]: Article(
            title=row["title"],
            description=row["description"],
            url=row["url"],
            published_at=datetime.fromisoformat(row["published_at"]),
            source=row["source"],
            db_id=row["id"],
        )
        for row in rows
    }
    return [by_id[i] for i in ids if i in by_id]


async def get_total_count() -> int:
    """Возвращает общее количество статей в БД."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM articles") as cursor:
            row = await cursor.fetchone()
    return row[0] if row else 0
