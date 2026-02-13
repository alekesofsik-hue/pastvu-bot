"""Конфигурация VK-бота."""
from __future__ import annotations

import os

# ── Токен VK-бота (сообщества) ───────────────────────────────────────────────
VK_BOT_TOKEN: str = os.getenv("VK_BOT_TOKEN", "")
