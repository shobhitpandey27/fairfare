"""Tests for FairFare's city-first location selection API."""
import unittest
from unittest.mock import AsyncMock, patch

from backend import main
from backend.city_locations import _city_name, _in_india, _is_city_feature


class CityLocationHelperTests(unittest.TestCase):
    def test_indian_coordinates_are_accepted(self):
        self.assertTrue(_in_india(22.7, 75.8))

    def test_coordinates_outside_india_are_rejected(self):
        self.assertFalse(_in_india(40.7, -74.0))

    def test_city_name_uses_town_when_city_is_missing(self):
        self.assertEqual(_city_name({"town": "Mathura"}, "Fallback"), "Mathura")

    def test_city_search_accepts_photon_type_field(self):
        self.assertTrue(_is_city_feature({"type": "city"}))

    def test_city_search_accepts_suburb_classification(self):
        self.assertTrue(_is_city_feature({"osm_value": "suburb"}))

    def test_city_search_rejects_non_settlement_features(self):
        self.assertFalse(_is_city_feature({"osm_value": "restaurant", "type": "house"}))


class CityFirstEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_city_search_returns_selectable_city_records(self):
        expected = [{"name": "Mathura", "label": "Mathura, Uttar Pradesh, India"}]
        with patch("backend.main.search_cities", new=AsyncMock(return_value=expected)):
            result = await main.read_city_search("Mathura")
        self.assertEqual(result["cities"], expected)

    async def test_city_locations_returns_directory_payload(self):
        expected = {
            "city": "Mathura", "locations": [{"name": "Mathura Junction"}],
            "count": 1, "source": "OpenStreetMap",
        }
        with patch("backend.main.list_city_locations", new=AsyncMock(return_value=expected)):
            result = await main.read_city_locations("Mathura")
        self.assertEqual(result, expected)


if __name__ == "__main__":
    unittest.main()
