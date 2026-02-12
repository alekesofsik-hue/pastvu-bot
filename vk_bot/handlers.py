"""Обработчики сообщений и callback-событий VK."""
from __future__ import annotations

import json

import aiohttp
from vkbottle import (
    API,
    Callback,
    GroupEventType,
    GroupTypes,
    Keyboard,
    KeyboardButtonColor,
    Text,
)
from vkbottle.bot import BotLabeler, Message

from vk_bot.upload import upload_photos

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

# ── Labeler (регистрация обработчиков) ───────────────────────────────────────

labeler = BotLabeler()

# ── Ссылка на VK API (устанавливается при старте бота) ───────────────────────

_api: API | None = None

# ── Хранилище состояний пользователей (аналог context.user_data в Telegram) ──

_user_data: dict[int, dict] = {}

# Состояния пошагового диалога
STATE_ASK_COORDS = "ask_coords"
STATE_ASK_RADIUS = "ask_radius"
STATE_ASK_YEARS = "ask_years"

RATE_LIMIT_MSG = "Слишком много запросов. Подождите минуту и попробуйте снова."


def init(api: API) -> None:
    """Инициализирует ссылку на VK API (вызывается при старте бота)."""
    global _api
    _api = api


def _get_data(peer_id: int) -> dict:
    """Возвращает (создавая при необходимости) данные пользователя."""
    return _user_data.setdefault(peer_id, {})


def _clear_data(peer_id: int) -> None:
    """Полностью очищает данные пользователя."""
    _user_data.pop(peer_id, None)


# ═════════════════════════════════════════════════════════════════════════════
#  Клавиатуры
# ═════════════════════════════════════════════════════════════════════════════


def _main_keyboard() -> str:
    """Постоянная клавиатура с основными действиями."""
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("🔍 Поиск"), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("❓ Помощь"), color=KeyboardButtonColor.SECONDARY)
    return kb.get_json()


def _nav_keyboard(has_prev: bool, has_next: bool) -> str:
    """Inline-клавиатура навигации по результатам."""
    kb = Keyboard(inline=True)
    if has_prev:
        kb.add(Callback("⬅️ Назад", payload={"cmd": "prev"}))
    if has_next:
        kb.add(Callback("➡️ Далее", payload={"cmd": "next"}))
    kb.add(
        Callback("🛑 Стоп", payload={"cmd": "stop"}),
        color=KeyboardButtonColor.NEGATIVE,
    )
    return kb.get_json()


def _expand_keyboard(radii: list[int]) -> str:
    """Inline-клавиатура для расширения радиуса."""
    kb = Keyboard(inline=True)
    for i, r in enumerate(radii):
        if i > 0 and i % 3 == 0:
            kb.row()
        kb.add(Callback(f"🔍 {r} м", payload={"cmd": "expand", "radius": r}))
    kb.row()
    kb.add(
        Callback("🛑 Отмена", payload={"cmd": "stop"}),
        color=KeyboardButtonColor.NEGATIVE,
    )
    return kb.get_json()


# ═════════════════════════════════════════════════════════════════════════════
#  Обработчик: /start (помощь)
# ═════════════════════════════════════════════════════════════════════════════


@labeler.message(
    text=["/start", "начать", "Начать", "/help", "помощь", "❓ Помощь", "❓ помощь"],
)
async def start_handler(message: Message):
    """Справка по боту."""
    text = (
        "Привет! Я нахожу исторические фото с PastVu вокруг заданной точки.\n\n"
        "Как пользоваться:\n"
        "• /search <lat> <lon> [radius_м] [годы]\n"
        f"    /search 55.05944 82.91250  (радиус {DEFAULT_RADIUS} м)\n"
        "    /search 55.05944 82.91250 1000\n"
        "    /search 55.05944 82.91250 1000 1950-1980\n"
        f"• Просто пришли координаты (55.05942 82.912506) — сразу ищу в радиусе {DEFAULT_RADIUS} м.\n"
        f"• Пришли геопозицию — сразу ищу в радиусе {DEFAULT_RADIUS} м.\n"
        '• Нажми "🔍 Поиск" — пошаговый режим (с выбором радиуса и годов).\n'
        "• /stop — остановить текущий поиск.\n"
        "\nЕсли ничего не нашлось — предложу увеличить радиус."
    )
    await message.answer(text, keyboard=_main_keyboard())


# ═════════════════════════════════════════════════════════════════════════════
#  Обработчик: /search (поиск)
# ═════════════════════════════════════════════════════════════════════════════


@labeler.message(
    text=[
        "/search <args>",
        "/поиск <args>",
        "поиск <args>",
    ],
)
async def search_with_args(message: Message, args: str = ""):
    """Команда поиска с аргументами."""
    args = sanitize_text(args)
    parts = args.split()
    if len(parts) >= 2:
        coords = parse_coordinates(sanitize_text(" ".join(parts[:2])))
        radius = DEFAULT_RADIUS
        year_from = year_to = None
        if len(parts) >= 3:
            r = safe_int(parts[2])
            if r is not None:
                radius = r
            else:
                coords = None
        if len(parts) >= 4:
            year_from, year_to = parse_year_range(sanitize_text(parts[3]))
        if coords:
            lat, lon = coords
            await _start_search(message, lat, lon, radius, year_from, year_to)
            return

    # Аргументы не распознаны — запускаем диалог
    await _begin_dialog(message)


@labeler.message(
    text=["/search", "/поиск", "поиск", "🔍 Поиск", "🔍 поиск"],
)
async def search_no_args(message: Message):
    """Команда поиска без аргументов — запуск пошагового диалога."""
    await _begin_dialog(message)


async def _begin_dialog(message: Message) -> None:
    """Запускает пошаговый диалог поиска."""
    data = _get_data(message.peer_id)
    data["state"] = STATE_ASK_COORDS
    await message.answer(
        "Отправь координаты (широта долгота).\n"
        "Примеры:\n"
        "55.05944 82.91250\n"
        "55.05944, 82.91250\n"
        "55,05944 82,91250"
    )


# ═════════════════════════════════════════════════════════════════════════════
#  Обработчик: /stop
# ═════════════════════════════════════════════════════════════════════════════


@labeler.message(text=["/stop", "стоп", "Стоп", "отмена", "Отмена"])
async def stop_handler(message: Message):
    """Остановка текущего поиска."""
    _clear_data(message.peer_id)
    await message.answer(
        "Остановлено. Запусти /search для нового поиска.",
        keyboard=_main_keyboard(),
    )


# ═════════════════════════════════════════════════════════════════════════════
#  Обработчик-«сетка»: все остальные сообщения (диалог + координаты + гео)
# ═════════════════════════════════════════════════════════════════════════════


@labeler.message()
async def fallback_handler(message: Message):
    """Обрабатывает свободный текст, координаты и геопозицию."""
    # ── Геопозиция (приоритетнее состояния) ──────────────────────────────
    if message.geo:
        lat = message.geo.coordinates.latitude
        lon = message.geo.coordinates.longitude
        await _start_search(message, lat, lon, DEFAULT_RADIUS, None, None)
        return

    data = _get_data(message.peer_id)
    state = data.get("state")
    text = sanitize_text(message.text)

    # ── Пошаговый диалог ─────────────────────────────────────────────────
    if state == STATE_ASK_COORDS:
        coords = parse_coordinates(sanitize_text(text))
        if not coords:
            await message.answer(
                "Не получилось распознать координаты. "
                "Попробуй ещё раз в формате: 55.05944 82.91250."
            )
            return
        data["coords"] = list(coords)
        data["state"] = STATE_ASK_RADIUS
        await message.answer(
            f"Радиус поиска в метрах (1–{MAX_RADIUS}, по умолчанию {DEFAULT_RADIUS})?"
        )
        return

    if state == STATE_ASK_RADIUS:
        radius = safe_int(text)
        if radius is None:
            await message.answer("Нужно целое число метров, например 500.")
            return
        data["radius"] = clamp_radius(radius)
        data["state"] = STATE_ASK_YEARS
        await message.answer(
            "Если хочешь ограничить по годам, введи, например, 1950-1980 или 1960.\n"
            "Если не нужно — введи 0."
        )
        return

    if state == STATE_ASK_YEARS:
        year_from, year_to = parse_year_range(sanitize_text(text))
        coords = data.get("coords")
        radius = data.get("radius")
        if not coords or not radius:
            await message.answer("Что-то пошло не так. Начни заново: /search")
            _clear_data(message.peer_id)
            return
        lat, lon = coords
        await _start_search(message, lat, lon, radius, year_from, year_to)
        return

    # ── Вне диалога: проверяем, похоже ли на координаты ──────────────────
    if COORDS_LINE.match(text):
        coords = parse_coordinates(text)
        if coords:
            lat, lon = coords
            await _start_search(message, lat, lon, DEFAULT_RADIUS, None, None)
            return

    # Неизвестный ввод — не отвечаем


# ═════════════════════════════════════════════════════════════════════════════
#  Callback-кнопки (inline-клавиатура)
# ═════════════════════════════════════════════════════════════════════════════


@labeler.raw_event(
    GroupEventType.MESSAGE_EVENT,
    dataclass=GroupTypes.MessageEvent,
)
async def callback_handler(event: GroupTypes.MessageEvent):
    """Обработчик нажатий inline-кнопок (навигация, расширение, стоп)."""
    peer_id = event.object.peer_id
    user_id = event.object.user_id
    event_id = event.object.event_id
    payload = event.object.payload or {}

    # Payload может прийти строкой — парсим если нужно
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            payload = {}

    # Подтверждаем получение события (убираем спиннер)
    await _api.messages.send_message_event_answer(
        event_id=event_id,
        user_id=user_id,
        peer_id=peer_id,
    )

    cmd = payload.get("cmd")
    data = _get_data(peer_id)

    # ── Стоп ─────────────────────────────────────────────────────────────
    if cmd == "stop":
        _clear_data(peer_id)
        await _api.messages.send(
            peer_id=peer_id,
            message="Остановлено. Готов к новому поиску: /search",
            keyboard=_main_keyboard(),
            random_id=0,
        )
        return

    # ── Rate limit (навигация обращается к API) ────────────────────────
    if not check_rate_limit(user_id):
        await _api.messages.send(
            peer_id=peer_id,
            message=RATE_LIMIT_MSG,
            random_id=0,
        )
        return

    # ── Навигация / расширение — нужен активный поиск ────────────────────
    q_dict = data.get("query")
    if not q_dict:
        await _api.messages.send(
            peer_id=peer_id,
            message="Нет активного поиска. Запусти /search.",
            keyboard=_main_keyboard(),
            random_id=0,
        )
        return

    q = SearchQuery(**q_dict)

    if cmd == "next":
        q.offset += BATCH_SIZE
    elif cmd == "prev":
        q.offset = max(0, q.offset - BATCH_SIZE)
    elif cmd == "expand":
        new_radius = payload.get("radius")
        if new_radius is None:
            return
        q.radius = clamp_radius(int(new_radius))
        q.offset = 0
        years_txt = format_years(q.year_from, q.year_to, style="search")
        await _api.messages.send(
            peer_id=peer_id,
            message=f"Расширяю поиск до {q.radius} м{years_txt}…",
            random_id=0,
        )
    else:
        return

    data["query"] = _query_to_dict(q)
    await _send_batch(peer_id, data)


# ═════════════════════════════════════════════════════════════════════════════
#  Запуск поиска
# ═════════════════════════════════════════════════════════════════════════════


async def _start_search(
    message: Message,
    lat: float,
    lon: float,
    radius: int,
    year_from: int | None,
    year_to: int | None,
) -> None:
    """Создаёт ``SearchQuery``, отправляет первый батч."""
    # ── Rate limit ───────────────────────────────────────────────────────
    if not check_rate_limit(message.from_id):
        await message.answer(RATE_LIMIT_MSG)
        return

    q = SearchQuery(
        lat=float(lat),
        lon=float(lon),
        radius=clamp_radius(radius),
        offset=0,
        year_from=year_from,
        year_to=year_to,
    )
    data = _get_data(message.peer_id)
    # Сбрасываем состояние диалога
    data.pop("state", None)
    data.pop("coords", None)
    data.pop("radius", None)
    data["query"] = _query_to_dict(q)

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await message.answer(
        f"Ищу в радиусе {q.radius} м от точки {q.lat:.6f}, {q.lon:.6f}{years_txt}…"
    )
    await _send_batch(message.peer_id, data)


# ═════════════════════════════════════════════════════════════════════════════
#  Вывод результатов
# ═════════════════════════════════════════════════════════════════════════════


async def _send_batch(peer_id: int, data: dict) -> None:
    """Запрашивает API PastVu и отправляет пачку фотографий."""
    q_dict = data.get("query")
    if not q_dict:
        await _api.messages.send(
            peer_id=peer_id,
            message="Нет активного поиска. Запусти /search.",
            random_id=0,
        )
        return

    q = SearchQuery(**q_dict)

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
        await _api.messages.send(
            peer_id=peer_id,
            message="Произошла ошибка при запросе к PastVu API. Попробуйте позже.",
            random_id=0,
        )
        return

    # ── Ничего не найдено ────────────────────────────────────────────────
    if not items:
        if q.offset == 0:
            await _suggest_expand(peer_id, q)
        else:
            await _api.messages.send(
                peer_id=peer_id,
                message="Дальше фотографий нет.",
                random_id=0,
            )
        return

    # ── Собираем описания и URL изображений ──────────────────────────────
    image_urls: list[str] = []
    descriptions: list[str] = []

    for idx, it in enumerate(items, 1):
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

        desc = f"{idx}. {short(title, 80)}"
        if year:
            desc += f" ({year})"
        if dist is not None:
            desc += f"\n   ~{int(dist)} м от точки поиска"
        if author:
            desc += f"\n   Автор: {author}"
        arrow = dir_arrow(dir_code)
        if arrow:
            desc += f"\n   Направление: {arrow} ({dir_code})"
        elif dir_code:
            desc += f"\n   Направление: {dir_code}"
        if cid:
            desc += f"\n   {PASTVU_PAGE.format(cid)}"

        descriptions.append(desc)

        if file_id:
            image_urls.append(PASTVU_BASE_IMAGE + file_id)

    if not image_urls:
        await _api.messages.send(
            peer_id=peer_id,
            message="Нашлись записи без файлов изображений.",
            random_id=0,
        )
        return

    # ── Загружаем фотографии в VK ───────────────────────────────────────
    attachments = await upload_photos(_api, peer_id, image_urls)

    # ── Формируем сообщение ──────────────────────────────────────────────
    years_info = format_years(q.year_from, q.year_to, style="info")
    header = (
        f"📷 Стр. {q.offset // BATCH_SIZE + 1}. "
        f"Точка: {q.lat:.5f}, {q.lon:.5f}; радиус: {q.radius} м{years_info}.\n\n"
    )
    text = header + "\n\n".join(descriptions)

    has_prev = q.offset > 0
    has_next = len(items) == BATCH_SIZE

    try:
        await _api.messages.send(
            peer_id=peer_id,
            message=text,
            attachment=",".join(attachments) if attachments else None,
            keyboard=_nav_keyboard(has_prev, has_next),
            dont_parse_links=True,
            random_id=0,
        )
    except Exception:
        logger.exception("Error while sending VK message")
        await _api.messages.send(
            peer_id=peer_id,
            message="Произошла ошибка при отправке фотографий. Попробуйте позже.",
            random_id=0,
        )


# ═════════════════════════════════════════════════════════════════════════════
#  Предложение увеличить радиус
# ═════════════════════════════════════════════════════════════════════════════


async def _suggest_expand(peer_id: int, q: SearchQuery) -> None:
    """Предлагает пользователю увеличить радиус, если результатов нет."""
    radii = suggest_radii(q.radius)

    if not radii:
        await _api.messages.send(
            peer_id=peer_id,
            message="Ничего не найдено в максимальном радиусе. Попробуй другую точку.",
            keyboard=_main_keyboard(),
            random_id=0,
        )
        return

    years_txt = format_years(q.year_from, q.year_to, style="search")
    await _api.messages.send(
        peer_id=peer_id,
        message=(
            f"В радиусе {q.radius} м{years_txt} ничего не нашлось.\n"
            "Попробовать увеличить радиус поиска?"
        ),
        keyboard=_expand_keyboard(radii),
        random_id=0,
    )


# ═════════════════════════════════════════════════════════════════════════════
#  Утилиты
# ═════════════════════════════════════════════════════════════════════════════


def _query_to_dict(q: SearchQuery) -> dict:
    """Сериализует ``SearchQuery`` в простой dict для хранения."""
    return {
        "lat": q.lat,
        "lon": q.lon,
        "radius": q.radius,
        "offset": q.offset,
        "year_from": q.year_from,
        "year_to": q.year_to,
    }
