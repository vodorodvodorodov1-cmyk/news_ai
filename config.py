"""
Конфигурация приложения.
Все чувствительные параметры читаются из переменных окружения или .env-файла.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # ── Telegram ──────────────────────────────────────────────────────────────
    BOT_TOKEN: str = "YOUR_BOT_TOKEN_HERE"

    # ── Модель эмбеддингов ────────────────────────────────────────────────────
    # Многоязычная лёгкая модель (поддерживает русский)
    EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # ── Векторная база ────────────────────────────────────────────────────────
    CHROMA_PATH: str = "./chroma_db"        # каталог для ChromaDB
    CHROMA_COLLECTION: str = "news"

    # ── SQLite ────────────────────────────────────────────────────────────────
    SQLITE_PATH: str = "./news.db"

    # ── Поиск ─────────────────────────────────────────────────────────────────
    TOP_K: int = 5                          # количество результатов
    MAX_DESCRIPTION_LEN: int = 200          # символов в превью

    # ── Планировщик ───────────────────────────────────────────────────────────
    UPDATE_INTERVAL_MINUTES: int = 30

    # ── RSS-ленты ─────────────────────────────────────────────────────────────
    RSS_FEEDS: List[str] = [
        "https://lenta.ru/rss/news",
        "https://rssexport.rbc.ru/rbcnews/news/30/full.rss",
        "https://www.vedomosti.ru/rss/news",
        "https://tass.ru/rss/v2.xml",
    ]


settings = Settings()
