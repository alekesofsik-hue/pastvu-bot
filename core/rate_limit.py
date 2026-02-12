"""Rate limiting — ограничение частоты запросов по user/peer ID."""
from __future__ import annotations

import time
from collections import defaultdict

from core.config import RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW, logger

# Хранилище: {user_id: [timestamp, timestamp, ...]}
_requests: dict[int, list[float]] = defaultdict(list)

# Максимальная длина текста для парсинга (символов)
MAX_INPUT_LENGTH = 500


def check_rate_limit(user_id: int) -> bool:
    """Проверяет, не превышен ли лимит запросов.

    Returns:
        ``True`` — запрос разрешён, ``False`` — лимит превышен.
    """
    if RATE_LIMIT_REQUESTS <= 0:
        return True  # лимитирование отключено

    now = time.monotonic()
    window_start = now - RATE_LIMIT_WINDOW
    history = _requests[user_id]

    # Удаляем устаревшие записи
    _requests[user_id] = [t for t in history if t > window_start]
    history = _requests[user_id]

    if len(history) >= RATE_LIMIT_REQUESTS:
        logger.info(
            "Rate limit exceeded for user %d: %d requests in %ds window",
            user_id,
            len(history),
            RATE_LIMIT_WINDOW,
        )
        return False

    history.append(now)
    return True


def sanitize_text(text: str | None) -> str:
    """Обрезает текст до безопасной длины и убирает лишние пробелы."""
    return (text or "")[:MAX_INPUT_LENGTH].strip()


def safe_int(text: str, max_digits: int = 7) -> int | None:
    """Безопасно парсит целое число из строки.

    Возвращает ``None`` если строка не является числом
    или превышает допустимую длину (``max_digits`` знаков).
    """
    t = text.strip()
    # Убираем ведущий минус для подсчёта длины цифр
    digits = t.lstrip("-")
    if not digits.isdigit():
        return None
    if len(digits) > max_digits:
        return None
    try:
        return int(t)
    except ValueError:
        return None
