"""Unit-тесты для модуля core/rate_limit."""
import time

import pytest

from core.rate_limit import check_rate_limit, safe_int, sanitize_text, _requests


@pytest.fixture(autouse=True)
def _clear_rate_limit_state():
    """Очищает состояние rate limit перед каждым тестом."""
    _requests.clear()
    yield
    _requests.clear()


# ═════════════════════════════════════════════════════════════════════════════
#  sanitize_text
# ═════════════════════════════════════════════════════════════════════════════


class TestSanitizeText:
    def test_normal_text(self):
        assert sanitize_text("hello world") == "hello world"

    def test_strips_whitespace(self):
        assert sanitize_text("  hello  ") == "hello"

    def test_truncates_long_text(self):
        long = "A" * 1000
        result = sanitize_text(long)
        assert len(result) == 500

    def test_none_input(self):
        assert sanitize_text(None) == ""

    def test_empty_string(self):
        assert sanitize_text("") == ""


# ═════════════════════════════════════════════════════════════════════════════
#  safe_int
# ═════════════════════════════════════════════════════════════════════════════


class TestSafeInt:
    def test_valid_number(self):
        assert safe_int("500") == 500
        assert safe_int("0") == 0
        assert safe_int("1") == 1

    def test_negative_number(self):
        assert safe_int("-5") == -5

    def test_whitespace(self):
        assert safe_int("  500  ") == 500

    def test_too_many_digits(self):
        assert safe_int("12345678") is None  # 8 digits > 7

    def test_within_digit_limit(self):
        assert safe_int("1234567") == 1234567  # 7 digits exactly

    def test_not_a_number(self):
        assert safe_int("abc") is None
        assert safe_int("12.5") is None
        assert safe_int("") is None

    def test_custom_max_digits(self):
        assert safe_int("1234", max_digits=3) is None
        assert safe_int("123", max_digits=3) == 123


# ═════════════════════════════════════════════════════════════════════════════
#  check_rate_limit
# ═════════════════════════════════════════════════════════════════════════════


class TestCheckRateLimit:
    def test_allows_first_request(self):
        assert check_rate_limit(1) is True

    def test_allows_within_limit(self, monkeypatch):
        """Должен пропустить до RATE_LIMIT_REQUESTS запросов."""
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_REQUESTS", 3)
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_WINDOW", 60)
        assert check_rate_limit(1) is True
        assert check_rate_limit(1) is True
        assert check_rate_limit(1) is True

    def test_blocks_over_limit(self, monkeypatch):
        """Блокирует после превышения лимита."""
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_REQUESTS", 2)
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_WINDOW", 60)
        assert check_rate_limit(1) is True
        assert check_rate_limit(1) is True
        assert check_rate_limit(1) is False

    def test_different_users_independent(self, monkeypatch):
        """Лимит считается отдельно для каждого пользователя."""
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_REQUESTS", 1)
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_WINDOW", 60)
        assert check_rate_limit(1) is True
        assert check_rate_limit(2) is True
        assert check_rate_limit(1) is False
        assert check_rate_limit(2) is False

    def test_disabled_when_zero(self, monkeypatch):
        """Если RATE_LIMIT_REQUESTS = 0, лимитирование отключено."""
        monkeypatch.setattr("core.rate_limit.RATE_LIMIT_REQUESTS", 0)
        for _ in range(50):
            assert check_rate_limit(1) is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
