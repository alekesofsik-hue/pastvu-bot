"""Unit-тесты для модуля core/ai."""
import pytest

from core.ai import (
    SearchIntent,
    _ai_requests,
    _build_batch_user_prompt,
    _cache,
    _cache_get,
    _cache_key,
    _cache_put,
    check_ai_rate_limit,
    generate_batch_summary,
    is_available,
    parse_search_intent,
)


@pytest.fixture(autouse=True)
def _clear_ai_state():
    """Очищает состояние кэша и rate limit перед каждым тестом."""
    _cache.clear()
    _ai_requests.clear()
    yield
    _cache.clear()
    _ai_requests.clear()


# ── is_available ─────────────────────────────────────────────────────────────


class TestIsAvailable:
    def test_disabled(self, monkeypatch):
        """AI_ENABLED=False → недоступен."""
        monkeypatch.setattr("core.ai.AI_ENABLED", False)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test-key")
        assert is_available() is False

    def test_enabled_without_key(self, monkeypatch):
        """AI_ENABLED=True, но без ключа — недоступен."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "")
        assert is_available() is False

    def test_enabled_with_key(self, monkeypatch):
        """AI_ENABLED=True + ключ → доступен."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test-key")
        assert is_available() is True


# ── check_ai_rate_limit ─────────────────────────────────────────────────────


class TestCheckAiRateLimit:
    def test_allows_first_request(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_REQUESTS", 3)
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_WINDOW", 60)
        assert check_ai_rate_limit(1) is True

    def test_blocks_over_limit(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_REQUESTS", 2)
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_WINDOW", 60)
        assert check_ai_rate_limit(1) is True
        assert check_ai_rate_limit(1) is True
        assert check_ai_rate_limit(1) is False

    def test_different_users_independent(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_REQUESTS", 1)
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_WINDOW", 60)
        assert check_ai_rate_limit(1) is True
        assert check_ai_rate_limit(2) is True
        assert check_ai_rate_limit(1) is False

    def test_disabled_when_zero(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_RATE_LIMIT_REQUESTS", 0)
        for _ in range(50):
            assert check_ai_rate_limit(1) is True


# ── LRU-кэш ─────────────────────────────────────────────────────────────────


class TestCache:
    def test_cache_key_deterministic(self):
        k1 = _cache_key("a", "b")
        k2 = _cache_key("a", "b")
        assert k1 == k2

    def test_cache_key_different_input(self):
        k1 = _cache_key("a", "b")
        k2 = _cache_key("a", "c")
        assert k1 != k2

    def test_cache_put_and_get(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_CACHE_SIZE", 10)
        _cache_put("k1", "value1")
        assert _cache_get("k1") == "value1"

    def test_cache_miss(self):
        assert _cache_get("nonexistent") is None

    def test_cache_eviction(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_CACHE_SIZE", 2)
        _cache_put("k1", "v1")
        _cache_put("k2", "v2")
        _cache_put("k3", "v3")  # k1 должен быть вытеснен
        assert _cache_get("k1") is None
        assert _cache_get("k2") == "v2"
        assert _cache_get("k3") == "v3"

    def test_cache_disabled_when_zero(self, monkeypatch):
        monkeypatch.setattr("core.ai.AI_CACHE_SIZE", 0)
        _cache_put("k1", "v1")
        assert _cache_get("k1") is None


# ── _build_batch_user_prompt ──────────────────────────────────────────────────


class TestBuildBatchUserPrompt:
    def test_basic_prompt(self):
        items = [
            {"title": "Улица Ленина", "year": 1960, "author": "Иванов"},
            {"title": "Площадь", "year": 1975},
        ]
        result = _build_batch_user_prompt(55.75, 37.62, 500, items)
        assert "55.75000" in result
        assert "37.62000" in result
        assert "500" in result
        assert "Улица Ленина" in result
        assert "1960" in result
        assert "Иванов" in result
        assert "Площадь" in result
        assert "1975" in result

    def test_empty_items(self):
        result = _build_batch_user_prompt(55.0, 37.0, 100, [])
        assert "Количество фото: 0" in result

    def test_missing_fields(self):
        items = [{"title": None, "year": None}]
        result = _build_batch_user_prompt(55.0, 37.0, 100, items)
        assert "Без названия" in result


# ── generate_batch_summary ───────────────────────────────────────────────────


class TestGenerateBatchSummary:
    @pytest.mark.asyncio
    async def test_returns_none_when_disabled(self, monkeypatch):
        """Если AI выключен — возвращает None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", False)
        items = [{"title": "Test", "year": 1960}]
        result = await generate_batch_summary(55.0, 37.0, 500, items)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_for_empty_items(self, monkeypatch):
        """Пустой список фото — None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        result = await generate_batch_summary(55.0, 37.0, 500, [])
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_when_feature_flag_off(self, monkeypatch):
        """AI включён, но AI_BATCH_SUMMARY=False — None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_BATCH_SUMMARY", False)
        items = [{"title": "Test", "year": 1960}]
        result = await generate_batch_summary(55.0, 37.0, 500, items)
        assert result is None


# ── parse_search_intent ──────────────────────────────────────────────────────


class TestParseSearchIntent:
    @pytest.mark.asyncio
    async def test_returns_none_when_disabled(self, monkeypatch):
        """Если AI выключен — None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", False)
        result = await parse_search_intent("Красная площадь 1960")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_when_feature_flag_off(self, monkeypatch):
        """AI включён, но AI_TEXT_SEARCH=False — None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_TEXT_SEARCH", False)
        result = await parse_search_intent("Красная площадь 1960")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_for_empty_text(self, monkeypatch):
        """Пустой текст — None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_TEXT_SEARCH", True)
        result = await parse_search_intent("")
        assert result is None

    @pytest.mark.asyncio
    async def test_parses_json_response(self, monkeypatch):
        """Правильный JSON от OpenAI → SearchIntent."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_TEXT_SEARCH", True)

        async def mock_chat(*args, **kwargs):
            return '{"place":"Красная площадь, Москва","year_from":1950,"year_to":1960,"radius":null}'

        monkeypatch.setattr("core.ai.chat_completion", mock_chat)

        result = await parse_search_intent("Красная площадь 1950-1960")
        assert isinstance(result, SearchIntent)
        assert result.place == "Красная площадь, Москва"
        assert result.year_from == 1950
        assert result.year_to == 1960
        assert result.radius is None

    @pytest.mark.asyncio
    async def test_handles_markdown_wrapped_json(self, monkeypatch):
        """JSON обёрнут в markdown — корректно парсится."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_TEXT_SEARCH", True)

        async def mock_chat(*args, **kwargs):
            return '```json\n{"place":"Москва","year_from":null,"year_to":null,"radius":500}\n```'

        monkeypatch.setattr("core.ai.chat_completion", mock_chat)

        result = await parse_search_intent("Москва 500м")
        assert isinstance(result, SearchIntent)
        assert result.place == "Москва"
        assert result.radius == 500

    @pytest.mark.asyncio
    async def test_returns_none_for_invalid_json(self, monkeypatch):
        """Невалидный JSON от OpenAI → None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_TEXT_SEARCH", True)

        async def mock_chat(*args, **kwargs):
            return "Не могу распознать запрос."

        monkeypatch.setattr("core.ai.chat_completion", mock_chat)

        result = await parse_search_intent("абра кадабра")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_for_empty_place(self, monkeypatch):
        """JSON без place → None."""
        monkeypatch.setattr("core.ai.AI_ENABLED", True)
        monkeypatch.setattr("core.ai.OPENAI_API_KEY", "sk-test")
        monkeypatch.setattr("core.ai.AI_TEXT_SEARCH", True)

        async def mock_chat(*args, **kwargs):
            return '{"place":"","year_from":null,"year_to":null,"radius":null}'

        monkeypatch.setattr("core.ai.chat_completion", mock_chat)

        result = await parse_search_intent("просто текст")
        assert result is None


# ── SearchIntent dataclass ──────────────────────────────────────────────────


class TestSearchIntent:
    def test_defaults(self):
        intent = SearchIntent(place="Москва")
        assert intent.place == "Москва"
        assert intent.year_from is None
        assert intent.year_to is None
        assert intent.radius is None

    def test_with_all_fields(self):
        intent = SearchIntent(place="Москва", year_from=1950, year_to=1960, radius=1000)
        assert intent.year_from == 1950
        assert intent.year_to == 1960
        assert intent.radius == 1000


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
