"""Обработчики команд и callback-запросов Telegram."""
from __future__ import annotations

import aiohttp
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Update,
)
from telegram.ext import ContextTypes, ConversationHandler

from telegram_bot.config import ASK_COORDS, ASK_RADIUS, ASK_YEARS

from core.api import pastvu_nearest
from core.config import (
    BATCH_SIZE,
    DEFAULT_RADIUS,
    MAX_RADIUS,
    PASTVU_BASE_IMAGE,
    PASTVU_PAGE,
    logger,
)
from core.models import SearchQuery
from core.rate_limit import check_rate_limit, safe_int, sanitize_text
from core.utils import (
    COORDS_LINE,
    clamp_radius,
    dir_arrow,
    format_years,
    haversine_m,
    parse_coordinates,
    parse_year_range,
    short,
    suggest_radii,
)

RATE_LIMIT_MSG = "Слишком много запросов. Подождите минуту и попробуйте снова."


def _uid(update: Update) -> int:
    """Извлекает user_id из Update (для rate limit)."""
    user = update.effective_user
    return user.id if user else 0


# ─── /start ──────────────────────────────────────────────────────────────────


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Справка по боту."""
    text = (
        "Привет! Я нахожу исторические фото с PastVu вокруг заданной точки.\n\n"
        "Как пользоваться:\n"
        "• /search <lat> <lon> [radius_м] [годы]\n"
        f"    /search 55.05944 82.91250  (радиус {DEFAULT_RADIUS} м)\n"
        "    /search 55.05944 82.91250 1000\n"
        "    /search 55.05944 82.91250 1000 1950-1980\n"
        f"• Просто пришли геопозицию (пин) — сразу ищу в радиусе {DEFAULT_RADIUS} м.\n"
        f"• Просто пришли координаты (55.05942 82.912506) — сразу ищу в радиусе {DEFAULT_RADIUS} м.\n"
        "• /search — пошаговый режим (с выбором радиуса и годов).\n"
        "• /stop — остановить текущий поиск.\n"
        "\nЕсли ничего не нашлось — предложу увеличить радиус."
    )
    await update.message.reply_text(text)


# ─── /search (точка входа) ───────────────────────────────────────────────────


async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Команда ``/search`` — с аргументами или запуск диалога."""
    args = context.args or []
    if len(args) >= 2:
        coords = parse_coordinates(sanitize_text(" ".join(args[:2])))
        radius = DEFAULT_RADIUS
        year_from = year_to = None
        if len(args) >= 3:
            r = safe_int(args[2])
            if r is not None:
                radius = r
            else:
                coords = None
        if len(args) >= 4:
            year_from, year_to = parse_year_range(sanitize_text(args[3]))
        if coords:
            lat, lon = coords
            return await _start_search(
                update, context, lat, lon, radius, year_from, year_to,
            )

    await update.message.reply_text(
        "Отправь координаты (широта долгота).\n"
        "Примеры:\n"
        "55.05944 82.91250\n"
        "55.05944, 82.91250\n"
        "55,05944 82,91250"
    )
    return ASK_COORDS


# ─── Шаги диалога ────────────────────────────────────────────────────────────


async def ask_coords(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Шаг: приём координат."""
    coords = parse_coordinates(sanitize_text(update.message.text))
    if not coords:
        await update.message.reply_text(
            "Не получилось распознать координаты. "
            "Попробуй ещё раз в формате: 55.05944 82.91250."
        )
        return ASK_COORDS

    context.user_data["coords"] = coords
    await update.message.reply_text(
        f"Радиус поиска в метрах (1–{MAX_RADIUS}, по умолчанию {DEFAULT_RADIUS})?"
    )
    return ASK_RADIUS


async def start_from_location(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Вход по геопозиции / venue: сразу стартует поиск с DEFAULT_RADIUS."""
    loc = update.message.location or (
        update.message.venue.location if update.message.venue else None
    )
    if not loc:
        return ConversationHandler.END
    lat, lon = float(loc.latitude), float(loc.longitude)
    return await _start_search(
        update, context, lat, lon, DEFAULT_RADIUS, None, None,
    )


async def coords_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Вход по «голой» строке с координатами — сразу поиск с DEFAULT_RADIUS."""
    text = sanitize_text(update.message.text)
    if not COORDS_LINE.match(text):
        return ConversationHandler.END
    coords = parse_coordinates(text)
    if not coords:
        return ConversationHandler.END
    lat, lon = coords
    return await _start_search(
        update, context, lat, lon, DEFAULT_RADIUS, None, None,
    )


async def ask_radius(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Шаг: приём радиуса."""
    radius = safe_int(sanitize_text(update.message.text))
    if radius is None:
        await update.message.reply_text("Нужно целое число метров, например 500.")
        return ASK_RADIUS
    context.user_data["radius"] = clamp_radius(radius)
    await update.message.reply_text(
        "Если хочешь ограничить по годам, введи, например, 1950-1980 или 1960.\n"
        "Если не нужно — введи 0."
    )
    return ASK_YEARS


async def ask_years(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Шаг: приём диапазона лет."""
    year_from, year_to = parse_year_range(sanitize_text(update.message.text))

    coords = context.user_data.get("coords")
    radius = context.user_data.get("radius")
    if not coords or not radius:
        await update.message.reply_text("Что-то пошло не так. Начни заново: /search")
        return ConversationHandler.END

    lat, lon = coords
    return await _start_search(
        update, context, lat, lon, radius, year_from, year_to,
    )


# ─── Запуск поиска ───────────────────────────────────────────────────────────


async def _start_search(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    lat: float,
    lon: float,
    radius: int,
    year_from: int | None,
    year_to: int | None,
) -> int:
    """Создаёт ``SearchQuery``, отправляет первый батч."""
    # ── Rate limit ───────────────────────────────────────────────────────
    if not check_rate_limit(_uid(update)):
        await update.message.reply_text(RATE_LIMIT_MSG)
        return ConversationHandler.END

    q = SearchQuery(
        lat=float(lat),
        lon=float(lon),
        radius=clamp_radius(radius),
        offset=0,
        year_from=year_from,
        year_to=year_to,
    )
    context.user_data["query"] = q

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await update.message.reply_text(
        f"Ищу в радиусе {q.radius} м от точки {q.lat:.6f}, {q.lon:.6f}{years_txt}…"
    )
    await _send_batch(update, context)
    return ConversationHandler.END


# ─── Вывод результатов ───────────────────────────────────────────────────────


async def _send_batch(
    update_or_query: Update, context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Запрашивает API и отправляет пачку фотографий."""
    if getattr(update_or_query, "callback_query", None):
        cq = update_or_query.callback_query
        chat = cq.message.chat
        reply = cq.message.reply_text
    else:
        msg = update_or_query.message
        chat = msg.chat
        reply = msg.reply_text

    q: SearchQuery | None = context.user_data.get("query")
    if not q:
        await reply("Нет активного поиска. Запусти /search.")
        return

    try:
        async with aiohttp.ClientSession() as session:
            items = await pastvu_nearest(
                session,
                lat=q.lat,
                lon=q.lon,
                radius=q.radius,
                limit=BATCH_SIZE,
                skip=q.offset,
                year_from=q.year_from,
                year_to=q.year_to,
            )
    except Exception:
        logger.exception("Error while fetching photos")
        await reply("Произошла ошибка при запросе к PastVu API. Попробуйте позже.")
        return

    # ── Ничего не найдено ────────────────────────────────────────────────
    if not items:
        if q.offset == 0:
            await _suggest_expand(reply, chat.id, context, q)
        else:
            await reply("Дальше фотографий нет.")
        return

    # ── Формируем медиа-группу ───────────────────────────────────────────
    media: list[InputMediaPhoto] = []
    for it in items:
        file_id = it.get("file")
        cid = it.get("cid")
        title = it.get("title") or "Без названия"
        year = it.get("year")
        geo = it.get("geo") or []
        author = it.get("author")
        dir_code = it.get("dir")

        lat2 = lon2 = None
        if isinstance(geo, list) and len(geo) >= 2:
            try:
                lat2 = float(geo[0])
                lon2 = float(geo[1])
            except (TypeError, ValueError):
                pass

        dist = None
        if lat2 is not None and lon2 is not None:
            dist = haversine_m(q.lat, q.lon, lat2, lon2)

        caption = short(title, 80)
        if year:
            caption += f" ({year})"
        if dist is not None:
            caption += f"\n~{int(dist)} м от точки поиска"
        if author:
            caption += f"\nАвтор: {author}"
        arrow = dir_arrow(dir_code)
        if arrow:
            caption += f"\nНаправление съёмки: {arrow} ({dir_code})"
        elif dir_code:
            caption += f"\nНаправление съёмки: {dir_code}"
        if cid:
            caption += f"\n{PASTVU_PAGE.format(cid)}"

        if file_id:
            media.append(InputMediaPhoto(PASTVU_BASE_IMAGE + file_id, caption=caption))

    if not media:
        await reply("Нашлись записи без файлов изображений.")
        return

    try:
        await context.bot.send_media_group(chat_id=chat.id, media=media)
    except Exception:
        logger.exception("Error while sending media group")
        await reply("Произошла ошибка при отправке фотографий. Попробуйте позже.")
        return

    # ── Кнопки навигации ─────────────────────────────────────────────────
    buttons: list[InlineKeyboardButton] = []
    if q.offset > 0:
        buttons.append(InlineKeyboardButton("⬅️ Назад", callback_data="prev"))
    if len(items) == BATCH_SIZE:
        buttons.append(InlineKeyboardButton("➡️ Далее", callback_data="next"))
    buttons.append(InlineKeyboardButton("🛑 Стоп", callback_data="stop"))

    years_info = format_years(q.year_from, q.year_to, style="info")
    await context.bot.send_message(
        chat_id=chat.id,
        text=(
            f"Стр. {q.offset // BATCH_SIZE + 1}. "
            f"Точка: {q.lat:.5f}, {q.lon:.5f}; радиус: {q.radius} м{years_info}.\n"
            "Нажимай «Далее»/«Назад», или /search для нового поиска."
        ),
        reply_markup=InlineKeyboardMarkup([buttons]),
        disable_web_page_preview=True,
    )


# ─── Предложение увеличить радиус ────────────────────────────────────────────


async def _suggest_expand(
    reply,
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    q: SearchQuery,
) -> None:
    """Предлагает пользователю увеличить радиус, если результатов нет."""
    radii = suggest_radii(q.radius)

    if not radii:
        await reply("Ничего не найдено в максимальном радиусе. Попробуй другую точку.")
        return

    buttons = [
        InlineKeyboardButton(f"🔍 {r} м", callback_data=f"expand:{r}")
        for r in radii
    ]
    buttons.append(InlineKeyboardButton("🛑 Отмена", callback_data="stop"))

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"В радиусе {q.radius} м{years_txt} ничего не нашлось.\n"
            "Попробовать увеличить радиус поиска?"
        ),
        reply_markup=InlineKeyboardMarkup([buttons]),
    )


# ─── Callback: расширение радиуса ────────────────────────────────────────────


async def on_expand(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик нажатия кнопки «Увеличить радиус»."""
    cq = update.callback_query
    await cq.answer()

    # ── Rate limit ───────────────────────────────────────────────────────
    if not check_rate_limit(_uid(update)):
        await cq.message.reply_text(RATE_LIMIT_MSG)
        return

    q: SearchQuery | None = context.user_data.get("query")
    if not q:
        await cq.message.reply_text("Нет активного поиска. Запусти /search.")
        return

    try:
        new_radius = int(cq.data.split(":")[1])
    except (IndexError, ValueError):
        return

    q.radius = clamp_radius(new_radius)
    q.offset = 0
    context.user_data["query"] = q

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await cq.message.reply_text(
        f"Расширяю поиск до {q.radius} м{years_txt}…"
    )
    await _send_batch(update, context)


# ─── Callback: навигация / стоп ──────────────────────────────────────────────


async def on_nav(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик кнопок «Далее» / «Назад» / «Стоп»."""
    cq = update.callback_query
    await cq.answer()
    action = cq.data

    q: SearchQuery | None = context.user_data.get("query")
    if not q:
        await cq.message.reply_text("Нет активного поиска. Запусти /search.")
        return

    if action == "stop":
        context.user_data.pop("query", None)
        await cq.message.reply_text("Остановлено. Готов к новому поиску: /search")
        return

    # ── Rate limit (только для next/prev — они обращаются к API) ─────────
    if not check_rate_limit(_uid(update)):
        await cq.message.reply_text(RATE_LIMIT_MSG)
        return

    if action == "next":
        q.offset += BATCH_SIZE
    elif action == "prev":
        q.offset = max(0, q.offset - BATCH_SIZE)

    context.user_data["query"] = q
    await _send_batch(update, context)


# ─── /stop ───────────────────────────────────────────────────────────────────


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Команда ``/stop`` — прекращает текущий поиск."""
    context.user_data.pop("query", None)
    await update.message.reply_text("Остановлено. Запусти /search для нового поиска.")
