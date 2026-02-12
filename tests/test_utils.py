"""
Unit-тесты для утилит парсинга и форматирования.
"""
import pytest

from core.config import MAX_RADIUS
from core.utils import (
    clamp_radius,
    dir_arrow,
    format_years,
    haversine_m,
    parse_coordinates,
    parse_year_range,
    short,
    suggest_radii,
)


class TestParseCoordinates:
    """Тесты для функции parse_coordinates."""

    def test_basic_coordinates(self):
        assert parse_coordinates("55.05944 82.91250") == (55.05944, 82.91250)
        assert parse_coordinates("55.0 82.0") == (55.0, 82.0)

    def test_coordinates_with_comma(self):
        assert parse_coordinates("55.05944, 82.91250") == (55.05944, 82.91250)
        assert parse_coordinates("55,05944 82,91250") == (55.05944, 82.91250)

    def test_negative_coordinates(self):
        assert parse_coordinates("-55.05944 -82.91250") == (-55.05944, -82.91250)
        assert parse_coordinates("55.05944 -82.91250") == (55.05944, -82.91250)

    def test_invalid_coordinates(self):
        assert parse_coordinates("") is None
        assert parse_coordinates("55.05944") is None
        assert parse_coordinates("abc def") is None
        assert parse_coordinates("95.0 82.0") is None
        assert parse_coordinates("55.0 200.0") is None

    def test_coordinates_with_text(self):
        assert parse_coordinates("Координаты: 55.05944 82.91250") == (55.05944, 82.91250)
        assert parse_coordinates("55.05944 82.91250 точка") == (55.05944, 82.91250)


class TestParseYearRange:
    """Тесты для функции parse_year_range."""

    def test_single_year(self):
        assert parse_year_range("1960") == (1960, 1960)
        assert parse_year_range("1950") == (1950, 1950)

    def test_year_range(self):
        assert parse_year_range("1950-1980") == (1950, 1980)
        assert parse_year_range("1980-1950") == (1950, 1980)

    def test_year_range_with_spaces(self):
        assert parse_year_range("1950 - 1980") == (1950, 1980)
        assert parse_year_range(" 1950-1980 ") == (1950, 1980)

    def test_no_filter(self):
        assert parse_year_range("") == (None, None)
        assert parse_year_range("0") == (None, None)
        assert parse_year_range("  0  ") == (None, None)

    def test_invalid_format(self):
        assert parse_year_range("abc") == (None, None)
        assert parse_year_range("19") == (None, None)
        assert parse_year_range("1950-") == (None, None)

    def test_year_limits(self):
        assert parse_year_range("1800") == (1800, 1800)
        assert parse_year_range("2100") == (2100, 2100)
        assert parse_year_range("1700") == (1800, 1800)
        assert parse_year_range("2200") == (2100, 2100)


class TestClampRadius:
    """Тесты для функции clamp_radius."""

    def test_normal_radius(self):
        assert clamp_radius(500) == 500
        assert clamp_radius(1) == 1
        assert clamp_radius(MAX_RADIUS) == MAX_RADIUS

    def test_too_large_radius(self):
        assert clamp_radius(15000) == MAX_RADIUS
        assert clamp_radius(20000) == MAX_RADIUS

    def test_too_small_radius(self):
        assert clamp_radius(0) == 1
        assert clamp_radius(-10) == 1


class TestHaversine:
    """Тесты для функции haversine_m."""

    def test_same_point(self):
        assert haversine_m(55.0, 82.0, 55.0, 82.0) == pytest.approx(0.0, abs=1.0)

    def test_known_distance(self):
        moscow_lat, moscow_lon = 55.7558, 37.6173
        spb_lat, spb_lon = 59.9343, 30.3351
        distance = haversine_m(moscow_lat, moscow_lon, spb_lat, spb_lon)
        assert 600_000 < distance < 700_000

    def test_short_distance(self):
        distance = haversine_m(55.0, 82.0, 55.001, 82.0)
        assert 100 < distance < 200


class TestShort:
    """Тесты для функции short."""

    def test_short_string(self):
        assert short("Hello") == "Hello"
        assert short("Test", 10) == "Test"

    def test_long_string(self):
        long_str = "A" * 100
        result = short(long_str, 80)
        assert len(result) == 80
        assert result.endswith("…")

    def test_empty_string(self):
        assert short("") == ""
        assert short("   ") == ""

    def test_custom_length(self):
        assert short("Hello World", 5) == "Hell…"


class TestDirArrow:
    """Тесты для функции dir_arrow."""

    def test_basic_directions(self):
        assert dir_arrow("n") == "↑"
        assert dir_arrow("s") == "↓"
        assert dir_arrow("e") == "→"
        assert dir_arrow("w") == "←"

    def test_diagonal_directions(self):
        assert dir_arrow("ne") == "↗"
        assert dir_arrow("nw") == "↖"
        assert dir_arrow("se") == "↘"
        assert dir_arrow("sw") == "↙"

    def test_case_insensitive(self):
        assert dir_arrow("N") == "↑"
        assert dir_arrow("NE") == "↗"

    def test_invalid_direction(self):
        assert dir_arrow("invalid") is None
        assert dir_arrow("") is None
        assert dir_arrow(None) is None


class TestFormatYears:
    """Тесты для функции format_years."""

    def test_no_filter(self):
        assert format_years(None, None) == ""
        assert format_years(None, None, style="info") == ""

    def test_single_year_search(self):
        assert format_years(1960, 1960, style="search") == " за 1960 год"

    def test_single_year_info(self):
        assert format_years(1960, 1960, style="info") == "; год: 1960"

    def test_range_search(self):
        assert format_years(1950, 1980, style="search") == " за период 1950–1980"

    def test_range_info(self):
        assert format_years(1950, 1980, style="info") == "; годы: 1950–1980"

    def test_partial_range(self):
        assert format_years(1950, None, style="search") == " за период 1950–…"
        assert format_years(None, 1980, style="info") == "; годы: …–1980"


class TestSuggestRadii:
    """Тесты для функции suggest_radii (пресеты: 500, 1000, 2500, 5000, 10000)."""

    def test_small_radius(self):
        """При малом радиусе предлагаются все пресеты."""
        result = suggest_radii(100)
        assert result == [500, 1000, 2500, 5000, 10000]

    def test_at_first_preset(self):
        """Если текущий равен первому пресету — предлагаются остальные."""
        result = suggest_radii(500)
        assert result == [1000, 2500, 5000, 10000]

    def test_between_presets(self):
        """Если текущий между пресетами — предлагаются только бо́льшие."""
        result = suggest_radii(800)
        assert result == [1000, 2500, 5000, 10000]

    def test_at_second_preset(self):
        """Если текущий равен 1000 — остаются 2500, 5000 и 10000."""
        result = suggest_radii(1000)
        assert result == [2500, 5000, 10000]

    def test_large_radius(self):
        """Если текущий 5000 — остаётся только 10000."""
        result = suggest_radii(5000)
        assert result == [10000]

    def test_at_max_radius(self):
        """Если уже на максимуме — пустой список."""
        result = suggest_radii(10000)
        assert result == []

    def test_above_max_radius(self):
        """Если текущий больше максимума — пустой список."""
        result = suggest_radii(15000)
        assert result == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
