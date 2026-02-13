"""Обработчики команд и callback-запросов Telegram."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

import aiohttp
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Update,
)
from telegram.ext import ContextTypes, ConversationHandler

from core.ai import generate_batch_summary, is_available, parse_search_intent
from core.api import pastvu_nearest
from core.config import (
    BATCH_SIZE,
    DEFAULT_RADIUS,
    MAX_RADIUS,
    PASTVU_BASE_IMAGE,
    PASTVU_PAGE,
    POPULAR_PLACES,
    RATE_LIMIT_MSG,
    logger,
)
from core.geocoder import geocode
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
from telegram_bot.config import ASK_COORDS, ASK_RADIUS, ASK_YEARS


def _uid(update: Update) -> int:
    """Извлекает user_id из Update (для rate limit)."""
    user = update.effective_user
    return user.id if user else 0


# ─── Главное меню (inline-клавиатура) ─────────────────────────────────────────


def _main_menu_keyboard() -> InlineKeyboardMarkup:
    """Inline-клавиатура главного меню."""
    ai_on = is_available()
    buttons = [
        [InlineKeyboardButton("🔍 Новый поиск", callback_data="menu:search")],
    ]
    if ai_on:
        buttons.append(
            [InlineKeyboardButton("💬 Поиск по названию", callback_data="menu:texthint")]
        )
    buttons.append(
        [InlineKeyboardButton("📍 Популярные места", callback_data="menu:popular")]
    )
    buttons.append(
        [
            InlineKeyboardButton("❓ Помощь", callback_data="menu:help"),
            InlineKeyboardButton("ℹ️ О боте", callback_data="menu:about"),
        ]
    )
    return InlineKeyboardMarkup(buttons)


# ─── /start ──────────────────────────────────────────────────────────────────

_WELCOME = (
    "🏛 <b>PastVu Bot</b> — машина времени в твоём телефоне\n"
    "\n"
    "Найди, как выглядело любое место десятки и сотни лет назад.\n"
    "Я ищу исторические фотографии на <a href=\"https://pastvu.com\">PastVu</a> "
    "и показываю их прямо в чате.\n"
    "\n"
    "👇 <b>Выбери действие:</b>"
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Приветствие с главным меню."""
    await update.message.reply_text(
        _WELCOME,
        reply_markup=_main_menu_keyboard(),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


# ─── /help ───────────────────────────────────────────────────────────────────

_HELP = (
    "📖 <b>Как пользоваться</b>\n"
    "\n"
    "<b>Способ 1 — Команда:</b>\n"
    "<code>/search 55.05944 82.91250</code>\n"
    "<code>/search 55.05944 82.91250 1000</code>\n"
    "<code>/search 55.05944 82.91250 1000 1950-1980</code>\n"
    "\n"
    "<b>Способ 2 — Координаты текстом:</b>\n"
    "Просто отправь <code>55.05944 82.91250</code>\n"
    "\n"
    "<b>Способ 3 — Геопозиция:</b>\n"
    f"Прикрепи 📍 геопозицию — найду фото в радиусе {DEFAULT_RADIUS} м\n"
    "\n"
    "<b>Способ 4 — Название места (AI):</b>\n"
    "Напиши, например:\n"
    "  <i>Красная площадь 1950-1960</i>\n"
    "  <i>Невский проспект, Петербург</i>\n"
    "\n"
    "<b>Навигация:</b>\n"
    "  ➡️ Далее / ⬅️ Назад — листай страницы\n"
    "  🔍 Увеличить радиус — если мало результатов\n"
    "\n"
    "<b>Команды:</b>\n"
    "  /search — пошаговый поиск\n"
    "  /stop — остановить текущий поиск\n"
    "  /help — эта справка\n"
    "  /start — главное меню"
)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Подробная справка по боту."""
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")],
    ])
    await update.message.reply_text(
        _HELP,
        reply_markup=keyboard,
        parse_mode="HTML",
    )


# ─── Callback: главное меню ──────────────────────────────────────────────────


async def on_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик кнопок главного меню."""
    cq = update.callback_query
    await cq.answer()
    action = cq.data.split(":")[1] if ":" in cq.data else ""

    if action == "main":
        await cq.message.edit_text(
            _WELCOME,
            reply_markup=_main_menu_keyboard(),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )

    elif action == "search":
        await cq.message.reply_text(
            "📌 <b>Отправь координаты или место:</b>\n"
            "\n"
            "• Координаты: <code>55.05944 82.91250</code>\n"
            "• Название: <i>Красная площадь Москва</i>\n"
            "• Геопозицию 📍 — кнопка «скрепка» → Геопозиция\n"
            "\n"
            "Или используй команду:\n"
            "<code>/search 55.05944 82.91250 1000 1950-1980</code>",
            parse_mode="HTML",
        )

    elif action == "texthint":
        await cq.message.reply_text(
            "💬 <b>Поиск по названию</b>\n"
            "\n"
            "Просто напиши мне название места — я распознаю его и найду "
            "исторические фотографии.\n"
            "\n"
            "<b>Примеры:</b>\n"
            "  <i>Красная площадь Москва 1950-1960</i>\n"
            "  <i>Невский проспект</i>\n"
            "  <i>Стадион Динамо Новосибирск</i>\n"
            "  <i>Эйфелева башня 1900</i>\n"
            "\n"
            "Можно указать годы — я отфильтрую по периоду.",
            parse_mode="HTML",
        )

    elif action == "popular":
        buttons = [
            [InlineKeyboardButton(
                p["label"],
                callback_data=f"place:{i}",
            )]
            for i, p in enumerate(POPULAR_PLACES)
        ]
        buttons.append(
            [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")]
        )
        await cq.message.edit_text(
            "📍 <b>Популярные места</b>\n"
            "\n"
            "Выбери место — я покажу исторические фотографии:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="HTML",
        )

    elif action == "help":
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")],
        ])
        await cq.message.edit_text(
            _HELP,
            reply_markup=keyboard,
            parse_mode="HTML",
        )

    elif action == "about":
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")],
            [InlineKeyboardButton(
                "🌐 PastVu.com",
                url="https://pastvu.com",
            )],
        ])
        ai_status = "✅ включён" if is_available() else "⛔ выключен"
        await cq.message.edit_text(
            "ℹ️ <b>О боте</b>\n"
            "\n"
            "Бот ищет исторические фотографии на "
            "<a href=\"https://pastvu.com\">PastVu</a> — "
            "крупнейшем архиве ретро-снимков городов мира.\n"
            "\n"
            f"📷 Размер страницы: {BATCH_SIZE} фото\n"
            f"📏 Радиус по умолчанию: {DEFAULT_RADIUS} м\n"
            f"🤖 AI-функции: {ai_status}\n"
            "\n"
            "Автор: @pastvu_finder_bot",
            reply_markup=keyboard,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )


# ─── Callback: популярные места ──────────────────────────────────────────────


async def on_popular_place(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Обработчик выбора популярного места."""
    cq = update.callback_query
    await cq.answer()

    try:
        idx = int(cq.data.split(":")[1])
    except (IndexError, ValueError):
        return

    if idx < 0 or idx >= len(POPULAR_PLACES):
        return

    place = POPULAR_PLACES[idx]
    lat = float(place["lat"])
    lon = float(place["lon"])
    label = place["label"]

    # ── Rate limit ───────────────────────────────────────────────────────
    if not check_rate_limit(_uid(update)):
        await cq.message.reply_text(RATE_LIMIT_MSG)
        return

    q = SearchQuery(
        lat=lat,
        lon=lon,
        radius=DEFAULT_RADIUS,
        offset=0,
    )
    context.user_data["query"] = q

    await cq.message.reply_text(
        f"{label}\n"
        f"Ищу в радиусе {DEFAULT_RADIUS} м от точки {lat:.6f}, {lon:.6f}…"
    )
    await _send_batch(update, context)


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
    """Вход по «голой» строке с координатами или текстовому поиску."""
    text = sanitize_text(update.message.text)

    # ── Координаты — классический путь ────────────────────────────────────
    if COORDS_LINE.match(text):
        coords = parse_coordinates(text)
        if coords:
            lat, lon = coords
            return await _start_search(
                update, context, lat, lon, DEFAULT_RADIUS, None, None,
            )

    # ── AI-поиск по тексту ────────────────────────────────────────────────
    return await _try_text_search(update, context, text)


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


# ─── AI-поиск по тексту ──────────────────────────────────────────────────────


async def _try_text_search(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
) -> int:
    """Пытается распознать текстовый запрос через AI и геокодер.

    Если AI выключен или текст не распознан — молча завершает.
    """
    intent = await parse_search_intent(text, user_id=_uid(update))
    if intent is None:
        return ConversationHandler.END

    await update.message.reply_text(f"🔍 Ищу место: {intent.place}…")

    candidates = await geocode(intent.place)
    if not candidates:
        await update.message.reply_text(
            f"Не удалось найти место «{intent.place}» на карте. "
            "Попробуй указать координаты или уточнить название."
        )
        return ConversationHandler.END

    radius = clamp_radius(intent.radius or DEFAULT_RADIUS)

    if len(candidates) == 1:
        # Единственный кандидат — сразу ищем
        c = candidates[0]
        return await _start_search(
            update, context, c.lat, c.lon, radius,
            intent.year_from, intent.year_to,
        )

    # Несколько кандидатов — предлагаем выбрать
    context.user_data["geo_candidates"] = [
        {"lat": c.lat, "lon": c.lon, "name": c.short_name}
        for c in candidates
    ]
    context.user_data["geo_intent"] = {
        "year_from": intent.year_from,
        "year_to": intent.year_to,
        "radius": radius,
    }

    buttons = [
        [InlineKeyboardButton(
            f"📍 {c.short_name}",
            callback_data=f"geochoice:{i}",
        )]
        for i, c in enumerate(candidates)
    ]
    buttons.append([InlineKeyboardButton("🛑 Отмена", callback_data="stop")])

    await update.message.reply_text(
        f"Найдено несколько мест «{intent.place}». Выбери нужное:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return ConversationHandler.END


async def on_geo_choice(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Обработчик выбора кандидата геокодера."""
    cq = update.callback_query
    await cq.answer()

    try:
        idx = int(cq.data.split(":")[1])
    except (IndexError, ValueError):
        return

    candidates = context.user_data.get("geo_candidates") or []
    intent_data = context.user_data.get("geo_intent") or {}

    if idx < 0 or idx >= len(candidates):
        await cq.message.reply_text("Результат устарел. Попробуй новый поиск.")
        return

    c = candidates[idx]
    radius = clamp_radius(intent_data.get("radius") or DEFAULT_RADIUS)
    year_from = intent_data.get("year_from")
    year_to = intent_data.get("year_to")

    # Убираем временные данные
    context.user_data.pop("geo_candidates", None)
    context.user_data.pop("geo_intent", None)

    # ── Rate limit ───────────────────────────────────────────────────────
    if not check_rate_limit(_uid(update)):
        await cq.message.reply_text(RATE_LIMIT_MSG)
        return

    q = SearchQuery(
        lat=float(c["lat"]),
        lon=float(c["lon"]),
        radius=radius,
        offset=0,
        year_from=year_from,
        year_to=year_to,
    )
    context.user_data["query"] = q

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await cq.message.reply_text(
        f"📍 {c['name']}\n"
        f"Ищу в радиусе {q.radius} м от точки {q.lat:.6f}, {q.lon:.6f}{years_txt}…"
    )
    await _send_batch(update, context)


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

    # ── AI-резюме батча (опционально) ───────────────────────────────────
    summary = await generate_batch_summary(
        q.lat, q.lon, q.radius, items,
        user_id=_uid(update_or_query),
    )

    # ── Кнопки навигации ─────────────────────────────────────────────────
    page = q.offset // BATCH_SIZE + 1
    nav_row: list[InlineKeyboardButton] = []
    if q.offset > 0:
        nav_row.append(InlineKeyboardButton("⬅️ Назад", callback_data="prev"))
    nav_row.append(InlineKeyboardButton(f"📄 Стр. {page}", callback_data="noop"))
    if len(items) == BATCH_SIZE:
        nav_row.append(InlineKeyboardButton("➡️ Далее", callback_data="next"))

    action_row = [
        InlineKeyboardButton("🔍 Новый поиск", callback_data="menu:search"),
        InlineKeyboardButton("🛑 Стоп", callback_data="stop"),
    ]

    keyboard = InlineKeyboardMarkup([nav_row, action_row])

    years_info = format_years(q.year_from, q.year_to, style="info")
    status_line = (
        f"📷 <b>Страница {page}</b>\n"
        f"📍 {q.lat:.5f}, {q.lon:.5f} · радиус {q.radius} м{years_info}\n"
    )
    if summary:
        status_line += f"\n💡 <i>{summary}</i>\n"

    await context.bot.send_message(
        chat_id=chat.id,
        text=status_line,
        reply_markup=keyboard,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


# ─── Предложение увеличить радиус ────────────────────────────────────────────


async def _suggest_expand(
    reply: Callable[..., Coroutine[Any, Any, Any]],
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    q: SearchQuery,
) -> None:
    """Предлагает пользователю увеличить радиус, если результатов нет."""
    radii = suggest_radii(q.radius)

    if not radii:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")],
        ])
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "😔 Ничего не найдено в максимальном радиусе.\n"
                "Попробуй другую точку или другой период."
            ),
            reply_markup=keyboard,
        )
        return

    expand_buttons = [
        InlineKeyboardButton(f"📏 {r} м", callback_data=f"expand:{r}")
        for r in radii
    ]
    bottom_row = [
        InlineKeyboardButton("🔍 Новый поиск", callback_data="menu:search"),
        InlineKeyboardButton("🛑 Отмена", callback_data="stop"),
    ]

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"🔎 В радиусе {q.radius} м{years_txt} ничего не нашлось.\n"
            "\n"
            "Попробовать увеличить радиус?"
        ),
        reply_markup=InlineKeyboardMarkup([expand_buttons, bottom_row]),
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
    """Обработчик кнопок «Далее» / «Назад» / «Стоп» / «noop»."""
    cq = update.callback_query
    await cq.answer()
    action = cq.data

    if action == "noop":
        return  # кнопка-индикатор, ничего не делаем

    q: SearchQuery | None = context.user_data.get("query")
    if not q:
        await cq.message.reply_text("Нет активного поиска. Запусти /search.")
        return

    if action == "stop":
        context.user_data.pop("query", None)
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")],
        ])
        await cq.message.reply_text(
            "✅ Поиск остановлен.",
            reply_markup=keyboard,
        )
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
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")],
    ])
    await update.message.reply_text(
        "✅ Поиск остановлен.",
        reply_markup=keyboard,
    )
