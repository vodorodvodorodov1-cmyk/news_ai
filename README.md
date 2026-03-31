# 📰 News Bot — умный Telegram-агрегатор новостей

Бот на **aiogram 3.x** с семантическим поиском по RSS-лентам:
получает новости, строит векторные эмбеддинги (sentence-transformers),
хранит их в **ChromaDB** и метаданные в **SQLite**.

---

## Структура проекта

```
news_bot/
├── main.py          # точка входа, запуск бота и планировщика
├── config.py        # настройки (pydantic-settings + .env)
├── database.py      # SQLite через aiosqlite — метаданные статей
├── parser.py        # парсинг RSS (feedparser + BeautifulSoup4)
├── vector_store.py  # ChromaDB + sentence-transformers
├── handlers.py      # aiogram-обработчики
├── requirements.txt
├── Dockerfile
└── .env.example
```

---

## Быстрый старт

### 1. Создайте бота в Telegram
Обратитесь к [@BotFather](https://t.me/BotFather) и получите токен.

### 2. Настройте окружение
```bash
cp .env.example .env
# Откройте .env и замените BOT_TOKEN на ваш токен
```

### 3. Установите зависимости
```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 4. Запустите
```bash
python main.py
```

При первом запуске бот автоматически:
1. Создаёт SQLite-базу (`news.db`)
2. Инициализирует ChromaDB (`chroma_db/`)
3. Скачивает модель эмбеддингов (~120 MB)
4. Парсит все RSS-ленты

---

## Команды бота

| Команда   | Описание                              |
|-----------|---------------------------------------|
| `/start`  | Приветствие и информация о боте       |
| `/update` | Принудительное обновление базы        |
| любой текст | Семантический поиск по 5 статьям    |

---

## Настройка RSS-лент

Отредактируйте `RSS_FEEDS` в `.env`:
```
RSS_FEEDS=["https://lenta.ru/rss/news","https://habr.com/ru/rss/best/daily/"]
```
Или измените список прямо в `config.py`.

---

## Docker

```bash
docker build -t news-bot .
docker run -d --env-file .env \
    -v $(pwd)/news.db:/app/news.db \
    -v $(pwd)/chroma_db:/app/chroma_db \
    news-bot
```

---

## Алгоритм ранжирования

Итоговый рейтинг каждой найденной статьи:

```
score = 0.75 × cos_similarity + 0.25 × freshness
```

где `freshness = exp(−ln2 × age_hours / 72)` — экспоненциальный
штраф за устаревание (период полураспада 72 часа).

Это означает: релевантность важнее свежести, но совсем старые статьи
опускаются вниз.

---

## Требования

- Python 3.10+
- ~300 MB RAM (модель sentence-transformers)
- ~120 MB дискового пространства под модель
