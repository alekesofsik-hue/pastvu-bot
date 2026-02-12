"""Конфигурация Telegram-бота."""
from __future__ import annotations

import os

# ── Токен Telegram ───────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN: str = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# ── Шаги диалога (ConversationHandler) ───────────────────────────────────────
ASK_COORDS, ASK_RADIUS, ASK_YEARS = range(3)
