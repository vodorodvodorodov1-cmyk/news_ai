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

def _age_penalty(published_at: datetime, half_life_hours: float = 72.0) -> float:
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
    return alpha * cosine_similarity + (1 - alpha) * _age_penalty(published_at)

class VectorStore:

    def __init__(self) -> None:
        logger.info("Загружаем модель эмбеддингов: %s …", settings.EMBEDDING_MODEL)
        self._model = SentenceTransformer(settings.EMBEDDING_MODEL)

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

    async def add_articles(self, articles: List[Article]) -> int:

        added = 0
        for article in articles:
            if await url_exists(article.url):
                continue

            db_id = await insert_article(article)
            if db_id is None:
                continue

            text = f"{article.title}. {article.description}"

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
        top_k = top_k or settings.TOP_K
        total = self._col.count()
        if total == 0:
            return []

        loop = asyncio.get_running_loop()
        query_embedding: List[float] = await loop.run_in_executor(
            None, lambda q=query: self._model.encode(q).tolist()
        )

        n_results = min(top_k * 3, total)
        results = self._col.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["metadatas", "distances"],
        )

        metadatas = results["metadatas"][0]
        distances = results["distances"][0]

        similarities = [1.0 - d / 2.0 for d in distances]

        db_ids = [int(m["db_id"]) for m in metadatas]
        articles = await get_articles_by_ids(db_ids)

        pairs: List[Tuple[Article, float]] = []
        for article, sim, meta in zip(articles, similarities, metadatas):
            try:
                pub = datetime.fromisoformat(meta["published_at"])
            except Exception:
                pub = datetime.now(tz=timezone.utc)
            score = _combined_score(sim, pub)
            pairs.append((article, score))
        pairs.sort(key=lambda x: x[1], reverse=True)
        return pairs[:top_k]

    def count(self) -> int:
        return self._col.count()
