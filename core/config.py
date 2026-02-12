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

# ── PastVu URL / API ────────────────────────────────────────────────────────
PASTVU_BASE_IMAGE = "https://pastvu.com/_p/d/"
PASTVU_PAGE = "https://pastvu.com/p/{}"
PASTVU_API = "https://pastvu.com/api2?method=photo.giveNearestPhotos"
PASTVU_API_MAX_LIMIT = 30  # максимальное значение limit, допускаемое API
