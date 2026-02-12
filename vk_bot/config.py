"""Конфигурация VK-бота."""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

# ── Токен VK-бота (сообщества) ───────────────────────────────────────────────
VK_BOT_TOKEN: str = os.environ.get("VK_BOT_TOKEN", "")
