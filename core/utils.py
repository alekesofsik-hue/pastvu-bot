"""Утилиты парсинга и форматирования."""
from __future__ import annotations

import math
import re

from core.config import EXPAND_RADIUS_PRESETS, MAX_RADIUS

# ── Регулярные выражения ─────────────────────────────────────────────────────
EARTH_RADIUS_M = 6_371_000.0  # средний радиус Земли в метрах

_float_re = re.compile(r"[-+]?\d{1,3}(?:[.,]\d+)?")
COORDS_LINE = re.compile(
    r"^\s*-?\d{1,2}(?:[.,]\d+)?\s*,?\s*-?\d{1,3}(?:[.,]\d+)?\s*$"
)


def parse_coordinates(text: str) -> tuple[float, float] | None:
    """Извлекает пару (lat, lon) из произвольной строки."""
    nums = [m.group(0).replace(",", ".") for m in _float_re.finditer(text or "")]
    if len(nums) < 2:
        return None
    try:
        lat = float(nums[0])
        lon = float(nums[1])
    except ValueError:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def clamp_radius(r: int) -> int:
    """Ограничивает радиус в пределах [1, MAX_RADIUS]."""
    if r < 1:
        return 1
    return min(r, MAX_RADIUS)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние между двумя точками (в метрах) по формуле гаверсинусов."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_M * c


def short(s: str, n: int = 80) -> str:
    """Обрезает строку до *n* символов, добавляя '…'."""
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def parse_year_range(text: str) -> tuple[int | None, int | None]:
    """Парсит строку с годом или диапазоном.

    Поддерживает:
      ``'1950'``, ``'1950-1980'``, ``'1980-1950'``,
      ``'0'`` или пусто → ``(None, None)``
    """
    t = (text or "").strip()
    if not t or t == "0":
        return None, None
    m = re.match(r"^\s*(\d{4})(?:\s*[-–]\s*(\d{4}))?\s*$", t)
    if not m:
        return None, None
    y1 = int(m.group(1))
    y2 = int(m.group(2)) if m.group(2) else y1
    if y1 > y2:
        y1, y2 = y2, y1
    y1 = max(1800, min(2100, y1))
    y2 = max(1800, min(2100, y2))
    return y1, y2


def dir_arrow(code: str | None) -> str | None:
    """Возвращает стрелку-юникод для кода направления съёмки."""
    if not code:
        return None
    mapping = {
        "n": "↑", "s": "↓", "e": "→", "w": "←",
        "ne": "↗", "nw": "↖", "se": "↘", "sw": "↙",
    }
    return mapping.get(code.lower())


def format_years(
    year_from: int | None,
    year_to: int | None,
    style: str = "search",
) -> str:
    """Форматирует диапазон лет для отображения.

    Args:
        year_from: начальный год (или None).
        year_to: конечный год (или None).
        style: ``"search"`` — для сообщения о начале поиска,
               ``"info"`` — для строки статуса батча.

    Returns:
        Отформатированную строку (пустую, если фильтр не задан).
    """
    if year_from and year_to and year_from == year_to:
        return f" за {year_from} год" if style == "search" else f"; год: {year_from}"
    if year_from or year_to:
        yf = year_from or "…"
        yt = year_to or "…"
        if style == "search":
            return f" за период {yf}–{yt}"
        return f"; годы: {yf}–{yt}"
    return ""


def suggest_radii(current: int) -> list[int]:
    """Возвращает список пресетов радиуса, бо́льших текущего.

    Фильтрует ``EXPAND_RADIUS_PRESETS`` — оставляет только значения,
    строго превышающие *current* и не превышающие ``MAX_RADIUS``.
    """
    return [r for r in EXPAND_RADIUS_PRESETS if current < r <= MAX_RADIUS]
