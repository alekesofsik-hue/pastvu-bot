"""Клиент PastVu API."""
from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import ClientError, ClientTimeout

from core.config import API_TIMEOUT, PASTVU_API, PASTVU_API_MAX_LIMIT, logger


async def pastvu_nearest(
    session: aiohttp.ClientSession,
    *,
    lat: float,
    lon: float,
    radius: int,
    limit: int,
    skip: int = 0,
    year_from: int | None = None,
    year_to: int | None = None,
) -> list[dict[str, Any]]:
    """``photo.giveNearestPhotos`` с учётом диапазона лет."""
    params: dict[str, Any] = {
        "geo": [float(lat), float(lon)],
        "distance": int(radius),
        "limit": min(int(limit), PASTVU_API_MAX_LIMIT),
    }
    if skip:
        params["skip"] = int(skip)
    if year_from is not None:
        params["year"] = int(year_from)
    if year_to is not None:
        params["year2"] = int(year_to)

    params_str = json.dumps(params, separators=(",", ":"))
    encoded_params = quote(params_str, safe="")
    url = f"{PASTVU_API}&params={encoded_params}"

    try:
        timeout = ClientTimeout(total=API_TIMEOUT)
        async with session.get(url, timeout=timeout) as resp:
            logger.debug("PastVu API request: %s", url)
            logger.debug("HTTP status: %s", resp.status)

            text = await resp.text()
            logger.debug("Response preview: %s", text[:200].replace(chr(10), " "))

            resp.raise_for_status()

            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                logger.error("Failed to parse PastVu JSON response")
                logger.debug("Response text: %s", text[:500])
                return []

        result = data.get("result")
        if isinstance(result, dict) and isinstance(result.get("photos"), list):
            logger.info("PastVu API returned %d photos", len(result["photos"]))
            return result["photos"]
        if isinstance(result, list):  # старый формат
            logger.info("PastVu API returned %d photos (legacy format)", len(result))
            return result

        logger.warning("Unexpected PastVu JSON structure: %s", type(result))
        logger.debug("Full response: %s", data)
        return []

    except ClientError:
        logger.error("Network error while calling PastVu API")
        return []
    except asyncio.TimeoutError:
        logger.error("Timeout (%ss) while calling PastVu API", API_TIMEOUT)
        return []
    except Exception:
        logger.exception("Unexpected error while calling PastVu API")
        return []
