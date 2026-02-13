"""Геокодер — преобразование названия места в координаты (OSM Nominatim)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import aiohttp
from aiohttp import ClientTimeout

from core.config import API_TIMEOUT, logger

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "pastvu-bot/2.0 (https://github.com/pastvu-bot)"
NOMINATIM_MAX_RESULTS = 5


@dataclass
class GeoCandidate:
    """Один результат геокодинга."""

    lat: float
    lon: float
    display_name: str

    @property
    def short_name(self) -> str:
        """Сокращённое название (первые 2–3 компонента адреса)."""
        parts = self.display_name.split(", ")
        return ", ".join(parts[:3])


async def geocode(query: str, *, limit: int = NOMINATIM_MAX_RESULTS) -> list[GeoCandidate]:
    """Ищет координаты по текстовому запросу через OSM Nominatim.

    Args:
        query: название места (город, улица, объект…).
        limit: максимум результатов.

    Returns:
        Список кандидатов (может быть пустым).
    """
    if not query or not query.strip():
        return []

    params: dict[str, Any] = {
        "q": query.strip(),
        "format": "json",
        "limit": limit,
        "addressdetails": 0,
        "accept-language": "ru",
    }
    headers = {"User-Agent": NOMINATIM_USER_AGENT}

    try:
        timeout = ClientTimeout(total=API_TIMEOUT)
        async with (
            aiohttp.ClientSession(timeout=timeout) as session,
            session.get(NOMINATIM_URL, params=params, headers=headers) as resp,
        ):
            logger.debug("Nominatim request: %s %s", resp.status, query)
            if resp.status != 200:
                logger.warning("Nominatim HTTP %d for query: %s", resp.status, query)
                return []
            data = await resp.json()
    except Exception:
        logger.exception("Nominatim request failed for: %s", query)
        return []

    results: list[GeoCandidate] = []
    for item in data:
        try:
            results.append(
                GeoCandidate(
                    lat=float(item["lat"]),
                    lon=float(item["lon"]),
                    display_name=item.get("display_name", query),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue

    logger.info("Nominatim: %d results for '%s'", len(results), query)
    return results
