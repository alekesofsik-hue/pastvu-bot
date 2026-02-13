"""AI-слой — взаимодействие с OpenAI API.

Все AI-функции проекта проходят через этот модуль.
При ``AI_ENABLED=0`` (по умолчанию) или при отсутствии ключа
модуль не делает внешних запросов — все публичные функции
возвращают ``None``.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

from core.config import (
    AI_BATCH_SUMMARY,
    AI_CACHE_SIZE,
    AI_ENABLED,
    AI_RATE_LIMIT_REQUESTS,
    AI_RATE_LIMIT_WINDOW,
    AI_TEXT_SEARCH,
    AI_TIMEOUT,
    OPENAI_API_KEY,
    OPENAI_MODEL,
    logger,
)

# ── Ленивая инициализация клиента ────────────────────────────────────────────
# Импорт openai только при включённом AI, чтобы без пакета бот работал штатно.

_client: Any | None = None


def _get_client() -> Any:
    """Возвращает (создаёт при первом вызове) ``AsyncOpenAI`` клиент."""
    global _client
    if _client is not None:
        return _client

    from openai import AsyncOpenAI  # noqa: TCH004

    _client = AsyncOpenAI(
        api_key=OPENAI_API_KEY,
        timeout=AI_TIMEOUT,
    )
    return _client


def is_available() -> bool:
    """``True`` если AI включён и ключ задан."""
    return AI_ENABLED and bool(OPENAI_API_KEY)


# ── Rate limit для AI-запросов ───────────────────────────────────────────────

_ai_requests: dict[int, list[float]] = {}


def check_ai_rate_limit(user_id: int) -> bool:
    """Проверяет отдельный rate limit для AI-запросов.

    Returns:
        ``True`` — запрос разрешён, ``False`` — лимит превышен.
    """
    if AI_RATE_LIMIT_REQUESTS <= 0:
        return True  # лимит отключён

    now = time.monotonic()
    window_start = now - AI_RATE_LIMIT_WINDOW
    history = _ai_requests.setdefault(user_id, [])

    # Очистка устаревших
    _ai_requests[user_id] = [t for t in history if t > window_start]
    history = _ai_requests[user_id]

    if len(history) >= AI_RATE_LIMIT_REQUESTS:
        logger.info(
            "AI rate limit exceeded for user %d: %d requests in %ds window",
            user_id,
            len(history),
            AI_RATE_LIMIT_WINDOW,
        )
        return False

    history.append(now)
    return True


# ── LRU-кэш AI-ответов ─────────────────────────────────────────────────────

_cache: OrderedDict[str, str] = OrderedDict()


def _cache_key(*parts: str) -> str:
    """Создаёт ключ кэша из произвольного набора строк."""
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode()).hexdigest()


def _cache_get(key: str) -> str | None:
    """Возвращает значение из кэша (или None)."""
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    return None


def _cache_put(key: str, value: str) -> None:
    """Кладёт значение в кэш с вытеснением по размеру."""
    if AI_CACHE_SIZE <= 0:
        return
    _cache[key] = value
    _cache.move_to_end(key)
    while len(_cache) > AI_CACHE_SIZE:
        _cache.popitem(last=False)


# ── Основной метод запроса ──────────────────────────────────────────────────


async def chat_completion(
    messages: Sequence[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.7,
    max_tokens: int = 256,
    cache_key_parts: Sequence[str] | None = None,
    user_id: int | None = None,
) -> str | None:
    """Общий метод запроса к OpenAI Chat Completion.

    Args:
        messages: список сообщений (system/user/assistant).
        model: модель (по умолчанию ``OPENAI_MODEL`` из конфига).
        temperature: температура генерации.
        max_tokens: максимум токенов ответа.
        cache_key_parts: если передано — ответ кэшируется по этим строкам.
        user_id: если передано — проверяется AI rate limit.

    Returns:
        Текст ответа модели или ``None`` при ошибке / отключённом AI.
    """
    if not is_available():
        return None

    # ── AI rate limit ────────────────────────────────────────────────────
    if user_id is not None and not check_ai_rate_limit(user_id):
        logger.debug("AI request skipped: rate limit for user %d", user_id)
        return None

    # ── Кэш ──────────────────────────────────────────────────────────────
    key: str | None = None
    if cache_key_parts is not None:
        key = _cache_key(*cache_key_parts)
        cached = _cache_get(key)
        if cached is not None:
            logger.debug("AI cache hit: %s", key[:16])
            return cached

    # ── Запрос к OpenAI ──────────────────────────────────────────────────
    try:
        client = _get_client()
        response = await client.chat.completions.create(
            model=model or OPENAI_MODEL,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        text = response.choices[0].message.content
        if not text:
            logger.warning("OpenAI returned empty content")
            return None

        text = text.strip()

        # Сохраняем в кэш
        if key is not None:
            _cache_put(key, text)

        logger.debug("OpenAI response (%d chars): %s", len(text), text[:100])
        return text

    except Exception:
        logger.exception("OpenAI API request failed")
        return None


# ── Промпты ─────────────────────────────────────────────────────────────────

_BATCH_SUMMARY_SYSTEM = (
    "Ты — лаконичный помощник-краевед. Пользователь ищет исторические "
    "фотографии на PastVu. По списку метаданных найденных фото "
    "напиши одно-два коротких предложения на русском языке: "
    "что объединяет эти снимки (место, эпоха, тематика). "
    "Не повторяй координаты и технические данные. "
    "Не начинай с «Эти фотографии…» — сразу суть."
)


def _build_batch_user_prompt(
    lat: float,
    lon: float,
    radius: int,
    items: Sequence[dict],
) -> str:
    """Формирует user-промпт для резюме батча из метаданных фото."""
    lines = [f"Точка: {lat:.5f}, {lon:.5f}; радиус {radius} м."]
    lines.append(f"Количество фото: {len(items)}.")
    lines.append("")
    for i, it in enumerate(items, 1):
        title = it.get("title") or "Без названия"
        year = it.get("year", "?")
        author = it.get("author") or ""
        parts = [f"{i}. «{title}» ({year})"]
        if author:
            parts.append(f"автор: {author}")
        lines.append(", ".join(parts))
    return "\n".join(lines)


# ── Публичные AI-функции ────────────────────────────────────────────────────


async def generate_batch_summary(
    lat: float,
    lon: float,
    radius: int,
    items: Sequence[dict],
    *,
    user_id: int | None = None,
) -> str | None:
    """Генерирует краткое резюме батча фотографий.

    Args:
        lat, lon, radius: параметры поиска.
        items: список элементов из PastVu API (dict с title, year, author…).
        user_id: ID пользователя (для AI rate limit).

    Returns:
        Текст резюме (1–2 предложения) или ``None``,
        если AI выключен, лимит превышен или произошла ошибка.
    """
    if not is_available() or not AI_BATCH_SUMMARY:
        return None

    if not items:
        return None

    user_prompt = _build_batch_user_prompt(lat, lon, radius, items)

    # Ключ кэша: координаты + радиус + набор (title, year) каждого фото
    cache_parts = [
        "batch_summary",
        f"{lat:.5f}",
        f"{lon:.5f}",
        str(radius),
    ]
    for it in items:
        cache_parts.append(f"{it.get('title', '')}|{it.get('year', '')}")

    return await chat_completion(
        messages=[
            {"role": "system", "content": _BATCH_SUMMARY_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.6,
        max_tokens=150,
        cache_key_parts=cache_parts,
        user_id=user_id,
    )


# ── Поиск по тексту: извлечение намерения ────────────────────────────────────

@dataclass
class SearchIntent:
    """Результат разбора текстового запроса на поиск."""

    place: str
    year_from: int | None = None
    year_to: int | None = None
    radius: int | None = None


_TEXT_SEARCH_SYSTEM = (
    "Ты — парсер поисковых запросов. Пользователь ищет исторические "
    "фотографии по названию места. Из его сообщения извлеки:\n"
    '- "place": название места для геокодинга (город, улица, объект). '
    "Только географическое название, без слов «фото», «старые» и т.п.\n"
    '- "year_from": начальный год (целое число или null).\n'
    '- "year_to": конечный год (целое число или null). '
    "Если указан один год, year_from = year_to = этот год.\n"
    '- "radius": радиус поиска в метрах (целое число или null, '
    "если пользователь не указал).\n\n"
    "Ответ — строго JSON-объект, без пояснений и markdown.\n"
    "Пример: пользователь пишет «Красная площадь Москва 1950-1960»\n"
    '→ {"place":"Красная площадь, Москва","year_from":1950,"year_to":1960,"radius":null}'
)


async def parse_search_intent(
    text: str,
    *,
    user_id: int | None = None,
) -> SearchIntent | None:
    """Извлекает намерение поиска из свободного текста.

    Использует OpenAI для NLU: текст → {place, year_from, year_to, radius}.

    Returns:
        ``SearchIntent`` или ``None`` если AI недоступен,
        текст не распознан, или произошла ошибка.
    """
    if not is_available() or not AI_TEXT_SEARCH:
        return None

    if not text or not text.strip():
        return None

    raw = await chat_completion(
        messages=[
            {"role": "system", "content": _TEXT_SEARCH_SYSTEM},
            {"role": "user", "content": text.strip()},
        ],
        temperature=0.0,
        max_tokens=200,
        cache_key_parts=["search_intent", text.strip().lower()],
        user_id=user_id,
    )

    if not raw:
        return None

    # Очищаем от возможного markdown-обрамления
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").removeprefix("json").strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        logger.warning("Failed to parse AI search intent JSON: %s", raw[:200])
        return None

    place = (data.get("place") or "").strip()
    if not place:
        return None

    year_from = data.get("year_from")
    year_to = data.get("year_to")
    radius = data.get("radius")

    # Валидация типов
    if year_from is not None:
        try:
            year_from = int(year_from)
        except (TypeError, ValueError):
            year_from = None
    if year_to is not None:
        try:
            year_to = int(year_to)
        except (TypeError, ValueError):
            year_to = None
    if radius is not None:
        try:
            radius = int(radius)
        except (TypeError, ValueError):
            radius = None

    return SearchIntent(
        place=place,
        year_from=year_from,
        year_to=year_to,
        radius=radius,
    )
