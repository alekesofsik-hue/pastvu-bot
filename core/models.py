"""Модели данных."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SearchQuery:
    """Текущее состояние поиска пользователя."""

    lat: float
    lon: float
    radius: int
    offset: int = 0
    year_from: int | None = None
    year_to: int | None = None
