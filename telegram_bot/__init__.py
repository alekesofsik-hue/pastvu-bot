"""PastVu Finder Bot — Telegram-адаптер."""
from __future__ import annotations

from telegram.error import Conflict
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from core.config import logger
from telegram_bot.config import ASK_COORDS, ASK_RADIUS, ASK_YEARS, TELEGRAM_BOT_TOKEN
from telegram_bot.handlers import (
    ask_coords,
    ask_radius,
    ask_years,
    coords_entry,
    help_cmd,
    on_expand,
    on_geo_choice,
    on_menu,
    on_nav,
    on_popular_place,
    search_cmd,
    start,
    start_from_location,
    stop_cmd,
)


def main() -> None:
    """Собирает приложение и запускает polling."""
    token = TELEGRAM_BOT_TOKEN
    if not token:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN env var")

    app: Application = ApplicationBuilder().token(token).build()

    # ── Диалог поиска ────────────────────────────────────────────────────
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("search", search_cmd),
            MessageHandler(filters.LOCATION | filters.VENUE, start_from_location),
            MessageHandler(filters.TEXT & ~filters.COMMAND, coords_entry),
        ],
        states={
            ASK_COORDS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ask_coords),
                MessageHandler(filters.LOCATION | filters.VENUE, start_from_location),
            ],
            ASK_RADIUS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ask_radius),
            ],
            ASK_YEARS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ask_years),
            ],
        },
        fallbacks=[CommandHandler("stop", stop_cmd)],
        name="search_conv",
        persistent=False,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(conv)

    # ── Callback-обработчики (порядок важен: от частного к общему) ─────
    app.add_handler(CallbackQueryHandler(on_menu, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(on_popular_place, pattern=r"^place:\d+$"))
    app.add_handler(CallbackQueryHandler(on_geo_choice, pattern=r"^geochoice:\d+$"))
    app.add_handler(CallbackQueryHandler(on_expand, pattern=r"^expand:\d+$"))
    app.add_handler(CallbackQueryHandler(on_nav, pattern=r"^(next|prev|stop|noop)$"))

    # ── Обработчик ошибок ────────────────────────────────────────────────
    async def error_handler(
        update: object, context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        error = context.error
        if isinstance(error, Conflict):
            logger.error(
                "Конфликт: уже запущен другой экземпляр бота с тем же токеном.\n"
                "Убедитесь, что только один экземпляр бота запущен одновременно.\n"
                "Проверьте фоновые процессы и остановите дубликаты."
            )
        else:
            logger.exception("Необработанное исключение: %s", error)

    app.add_error_handler(error_handler)

    # ── Запуск ───────────────────────────────────────────────────────────
    logger.info("Telegram bot is up. Press Ctrl+C to stop.")
    try:
        app.run_polling()
    except Conflict:
        logger.error(
            "Конфликт при запуске: уже запущен другой экземпляр бота.\n"
            "Убедитесь, что только один экземпляр бота запущен.\n"
            "Используйте 'ps aux | grep pastvu_telegram_bot' "
            "для поиска запущенных процессов."
        )
        raise
