"""
Векторное хранилище — ChromaDB + sentence-transformers.

Схема данных ChromaDB:
  document  — «title. description» (то, что индексируется)
  embedding — вектор из sentence-transformers
  metadata  — {db_id, published_at (ISO), source}
  id        — URL статьи (уникальный ключ)

Поиск: косинусное сходство + «штраф за возраст» для смешанной
сортировки по релевантности и свежести.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timezone
from typing import List, Tuple

import chromadb
from chromadb.config import Settings as ChromaSettings
from sentence_transformers import SentenceTransformer

from config import settings
from database import Article, get_articles_by_ids, insert_article, url_exists

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Вспомогательные функции
# ─────────────────────────────────────────────────────────────────────────────

def _age_penalty(published_at: datetime, half_life_hours: float = 72.0) -> float:
    """
    Экспоненциальный штраф за «устаревание» новости.
    Возвращает значение от 1.0 (свежая) до ~0 (очень старая).
    half_life_hours — время в часах, за которое вес снижается вдвое.
    """
    now = datetime.now(tz=timezone.utc)
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    age_hours = max((now - published_at).total_seconds() / 3600, 0)
    return math.exp(-math.log(2) * age_hours / half_life_hours)


def _combined_score(
    cosine_similarity: float,
    published_at: datetime,
    alpha: float = 0.75,
) -> float:
    """
    Итоговый рейтинг = α * cos_sim + (1-α) * freshness.
    alpha=0.75 отдаёт предпочтение релевантности, но учитывает свежесть.
    """
    return alpha * cosine_similarity + (1 - alpha) * _age_penalty(published_at)


# ─────────────────────────────────────────────────────────────────────────────
# Основной класс
# ─────────────────────────────────────────────────────────────────────────────

class VectorStore:
    """Инкапсулирует работу с ChromaDB и моделью эмбеддингов."""

    def __init__(self) -> None:
        logger.info("Загружаем модель эмбеддингов: %s …", settings.EMBEDDING_MODEL)
        self._model = SentenceTransformer(settings.EMBEDDING_MODEL)

        # ChromaDB с постоянным хранилищем на диске
        self._client = chromadb.PersistentClient(
            path=settings.CHROMA_PATH,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._col = self._client.get_or_create_collection(
            name=settings.CHROMA_COLLECTION,
            metadata={"hnsw:space": "cosine"},   # cosine distance
        )
        logger.info(
            "ChromaDB готов. Коллекция «%s»: %d документов.",
            settings.CHROMA_COLLECTION,
            self._col.count(),
        )

    # ── публичный API ─────────────────────────────────────────────────────────

    async def add_articles(self, articles: List[Article]) -> int:
        """
        Добавляет новые статьи (пропускает дубликаты по URL).
        Возвращает количество фактически добавленных.
        """
        added = 0
        for article in articles:
            if await url_exists(article.url):
                continue

            # Сохраняем в SQLite, получаем db_id
            db_id = await insert_article(article)
            if db_id is None:
                continue  # race condition — дубликат

            # Формируем текст для эмбеддинга
            text = f"{article.title}. {article.description}"

            # Вычисляем вектор (синхронно, но быстро)
            loop = asyncio.get_running_loop()
            embedding: List[float] = await loop.run_in_executor(
                None, lambda t=text: self._model.encode(t).tolist()
            )

            published_iso = (
                article.published_at.isoformat()
                if article.published_at.tzinfo
                else article.published_at.replace(tzinfo=timezone.utc).isoformat()
            )

            self._col.add(
                ids=[article.url],
                embeddings=[embedding],
                documents=[text],
                metadatas=[
                    {
                        "db_id": db_id,
                        "published_at": published_iso,
                        "source": article.source,
                    }
                ],
            )
            added += 1

        if added:
            logger.info("VectorStore: добавлено %d новых статей.", added)
        return added

    async def search(self, query: str, top_k: int = None) -> List[Tuple[Article, float]]:
        """
        Семантический поиск по запросу.

        Возвращает список пар (Article, score), отсортированных
        по убыванию комбинированного рейтинга (релевантность + свежесть).
        """
        top_k = top_k or settings.TOP_K
        total = self._col.count()
        if total == 0:
            return []

        # Вектор запроса
        loop = asyncio.get_running_loop()
        query_embedding: List[float] = await loop.run_in_executor(
            None, lambda q=query: self._model.encode(q).tolist()
        )

        # Запрашиваем с запасом, чтобы было из чего выбрать после ре-ранкинга
        n_results = min(top_k * 3, total)
        results = self._col.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["metadatas", "distances"],
        )

        metadatas = results["metadatas"][0]
        distances = results["distances"][0]   # cosine distance ∈ [0, 2]

        # Преобразуем distance в similarity: sim = 1 - distance/2
        similarities = [1.0 - d / 2.0 for d in distances]

        # Загружаем статьи из SQLite
        db_ids = [int(m["db_id"]) for m in metadatas]
        articles = await get_articles_by_ids(db_ids)

        # Составляем пары (article, combined_score)
        pairs: List[Tuple[Article, float]] = []
        for article, sim, meta in zip(articles, similarities, metadatas):
            try:
                pub = datetime.fromisoformat(meta["published_at"])
            except Exception:
                pub = datetime.now(tz=timezone.utc)
            score = _combined_score(sim, pub)
            pairs.append((article, score))

        # Сортируем по убыванию итогового рейтинга
        pairs.sort(key=lambda x: x[1], reverse=True)
        return pairs[:top_k]

    def count(self) -> int:
        """Количество проиндексированных документов."""
        return self._col.count()
