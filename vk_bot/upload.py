"""Загрузка фотографий в VK."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import aiohttp
from aiohttp import ClientTimeout

from core.config import API_TIMEOUT, logger

if TYPE_CHECKING:
    from vkbottle import API


async def upload_photos(
    api: API,
    peer_id: int,
    image_urls: list[str],
) -> list[str]:
    """Скачивает изображения по URL и загружает их в VK.

    Изображения скачиваются параллельно, затем по одному загружаются
    на сервер VK.

    Returns:
        Список строк-вложений вида ``photo<owner_id>_<id>``.
    """
    if not image_urls:
        return []

    try:
        server = await api.photos.get_messages_upload_server(peer_id=peer_id)
        upload_url = server.upload_url
    except Exception:
        logger.exception("Failed to get VK photo upload server")
        return []

    timeout = ClientTimeout(total=API_TIMEOUT)
    attachments: list[str] = []

    async with aiohttp.ClientSession(timeout=timeout) as session:
        # ── Скачиваем все изображения параллельно ────────────────────────
        async def _download(url: str) -> bytes | None:
            try:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        return await resp.read()
            except Exception:
                logger.warning("Failed to download image: %s", url)
            return None

        images = await asyncio.gather(*[_download(u) for u in image_urls])

        # ── Загружаем каждое в VK последовательно ────────────────────────
        for image_data in images:
            if image_data is None:
                continue
            try:
                form = aiohttp.FormData()
                form.add_field(
                    "photo",
                    image_data,
                    filename="photo.jpg",
                    content_type="image/jpeg",
                )
                async with session.post(upload_url, data=form) as resp:
                    result = await resp.json()

                photo_field = result.get("photo")
                if not photo_field or photo_field == "[]":
                    logger.warning("VK upload returned empty photo field")
                    continue

                saved = await api.photos.save_messages_photo(
                    photo=result["photo"],
                    server=result["server"],
                    hash=result["hash"],
                )
                if saved:
                    p = saved[0]
                    attachments.append(f"photo{p.owner_id}_{p.id}")
            except Exception:
                logger.warning("Failed to upload photo to VK", exc_info=True)
                continue

    if len(attachments) < len(image_urls):
        logger.warning(
            "Uploaded %d/%d photos to VK",
            len(attachments),
            len(image_urls),
        )

    return attachments
