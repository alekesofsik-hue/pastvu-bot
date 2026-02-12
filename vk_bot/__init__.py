"""PastVu Finder Bot — VK-адаптер."""
from __future__ import annotations

from vkbottle.bot import Bot

from vk_bot.config import VK_BOT_TOKEN
from vk_bot import handlers
from core.config import logger


def main() -> None:
    """Собирает VK-бота и запускает long polling."""
    if not VK_BOT_TOKEN:
        raise RuntimeError("Set VK_BOT_TOKEN env var")

    bot = Bot(token=VK_BOT_TOKEN)
    handlers.init(bot.api)
    bot.labeler.load(handlers.labeler)

    logger.info("VK bot is up. Press Ctrl+C to stop.")
    bot.run_forever()
