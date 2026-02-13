"""Общая конфигурация: загрузка .env, константы, логирование."""
from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

# ── .env ─────────────────────────────────────────────────────────────────────
load_dotenv()

# ── Логирование ──────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("pastvu_bot")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.getLogger().setLevel(getattr(logging, LOG_LEVEL, logging.INFO))

# ── Общие параметры из .env ──────────────────────────────────────────────────
BATCH_SIZE: int = int(os.getenv("BATCH_SIZE", "7"))
DEFAULT_RADIUS: int = int(os.getenv("DEFAULT_RADIUS", "500"))   # метров
MAX_RADIUS: int = int(os.getenv("MAX_RADIUS", "10000"))         # метров
API_TIMEOUT: int = int(os.getenv("API_TIMEOUT", "15"))           # секунд

# ── Rate limiting ────────────────────────────────────────────────────────────
RATE_LIMIT_REQUESTS: int = int(os.getenv("RATE_LIMIT_REQUESTS", "10"))
RATE_LIMIT_WINDOW: int = int(os.getenv("RATE_LIMIT_WINDOW", "60"))  # секунд

# Пресеты для предложения увеличить радиус (фиксированный список)
EXPAND_RADIUS_PRESETS: tuple[int, ...] = (500, 1000, 2500, 5000, 10000)

# ── Сообщения ───────────────────────────────────────────────────────────────
RATE_LIMIT_MSG = "Слишком много запросов. Подождите минуту и попробуйте снова."

# ── AI (OpenAI) ─────────────────────────────────────────────────────────────
AI_ENABLED: bool = os.getenv("AI_ENABLED", "0") == "1"
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
AI_TIMEOUT: int = int(os.getenv("AI_TIMEOUT", "30"))               # секунд
AI_RATE_LIMIT_REQUESTS: int = int(os.getenv("AI_RATE_LIMIT_REQUESTS", "5"))
AI_RATE_LIMIT_WINDOW: int = int(os.getenv("AI_RATE_LIMIT_WINDOW", "60"))  # секунд
AI_CACHE_SIZE: int = int(os.getenv("AI_CACHE_SIZE", "128"))

# Флаги отдельных AI-фич (работают только при AI_ENABLED=1)
AI_BATCH_SUMMARY: bool = os.getenv("AI_BATCH_SUMMARY", "1") == "1"
AI_TEXT_SEARCH: bool = os.getenv("AI_TEXT_SEARCH", "1") == "1"

# ── Популярные места (быстрый старт) ─────────────────────────────────────────
POPULAR_PLACES: tuple[dict, ...] = (
    {"label": "🏛 Красная площадь", "lat": 55.7539, "lon": 37.6208},
    {"label": "🌉 Невский проспект", "lat": 59.9343, "lon": 30.3351},
    {"label": "🏙 Красный проспект, Нск", "lat": 55.0304, "lon": 82.9207},
    {"label": "⛪ Арбат, Москва", "lat": 55.7498, "lon": 37.5916},
    {"label": "🌊 Набережная, Петербург", "lat": 59.9405, "lon": 30.3157},
    {"label": "🏔 Дворцовая площадь", "lat": 59.9390, "lon": 30.3158},
)

# ── PastVu URL / API ────────────────────────────────────────────────────────
PASTVU_BASE_IMAGE = "https://pastvu.com/_p/d/"
PASTVU_PAGE = "https://pastvu.com/p/{}"
PASTVU_API = "https://pastvu.com/api2?method=photo.giveNearestPhotos"
PASTVU_API_MAX_LIMIT = 30  # максимальное значение limit, допускаемое API
