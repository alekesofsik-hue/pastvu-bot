"""Unit-тесты для модуля core/geocoder."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.geocoder import GeoCandidate, geocode

# ── GeoCandidate ─────────────────────────────────────────────────────────────


class TestGeoCandidate:
    def test_short_name_trims_to_three_parts(self):
        c = GeoCandidate(lat=55.0, lon=37.0, display_name="Красная площадь, Москва, Россия, Евразия")
        assert c.short_name == "Красная площадь, Москва, Россия"

    def test_short_name_single_part(self):
        c = GeoCandidate(lat=55.0, lon=37.0, display_name="Москва")
        assert c.short_name == "Москва"

    def test_short_name_two_parts(self):
        c = GeoCandidate(lat=55.0, lon=37.0, display_name="Москва, Россия")
        assert c.short_name == "Москва, Россия"


# ── geocode: базовые проверки (без сети) ─────────────────────────────────────


class TestGeocodeEdgeCases:
    @pytest.mark.asyncio
    async def test_empty_query_returns_empty(self):
        result = await geocode("")
        assert result == []

    @pytest.mark.asyncio
    async def test_whitespace_query_returns_empty(self):
        result = await geocode("   ")
        assert result == []

    @pytest.mark.asyncio
    async def test_none_query_returns_empty(self):
        # type: ignore[arg-type]
        result = await geocode(None)  # noqa: PGH003
        assert result == []


# ── geocode: mock HTTP ───────────────────────────────────────────────────────


def _mock_session(response_data, *, status=200):
    """Создаёт mock для aiohttp.ClientSession с заданным ответом."""
    mock_resp = MagicMock()
    mock_resp.status = status
    mock_resp.json = AsyncMock(return_value=response_data)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=None)

    mock_session = MagicMock()
    mock_session.get = MagicMock(return_value=mock_resp)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=None)
    return mock_session


class TestGeocodeWithMock:
    @pytest.mark.asyncio
    async def test_single_result(self):
        """Один результат от Nominatim → один GeoCandidate."""
        data = [
            {
                "lat": "55.7539",
                "lon": "37.6208",
                "display_name": "Красная площадь, Москва, Россия",
            }
        ]
        mock_session = _mock_session(data)

        with patch("core.geocoder.aiohttp.ClientSession", return_value=mock_session):
            results = await geocode("Красная площадь Москва")

        assert len(results) == 1
        assert results[0].lat == pytest.approx(55.7539)
        assert results[0].lon == pytest.approx(37.6208)
        assert "Красная площадь" in results[0].display_name

    @pytest.mark.asyncio
    async def test_multiple_results(self):
        """Несколько результатов от Nominatim."""
        data = [
            {"lat": "55.75", "lon": "37.62", "display_name": "Красная площадь, Москва"},
            {"lat": "56.32", "lon": "44.00", "display_name": "Красная площадь, Нижний Новгород"},
        ]
        mock_session = _mock_session(data)

        with patch("core.geocoder.aiohttp.ClientSession", return_value=mock_session):
            results = await geocode("Красная площадь")

        assert len(results) == 2

    @pytest.mark.asyncio
    async def test_http_error_returns_empty(self):
        """HTTP ошибка → пустой список."""
        mock_session = _mock_session([], status=500)

        with patch("core.geocoder.aiohttp.ClientSession", return_value=mock_session):
            results = await geocode("Москва")

        assert results == []

    @pytest.mark.asyncio
    async def test_network_error_returns_empty(self):
        """Сетевая ошибка → пустой список."""
        mock_session = MagicMock()
        mock_session.get = MagicMock(side_effect=Exception("Network error"))
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch("core.geocoder.aiohttp.ClientSession", return_value=mock_session):
            results = await geocode("Москва")

        assert results == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
