"""Regression tests for matching geocoder labels to researched fare endpoints."""

import unittest


from backend.main import _place_matches
from backend.route_service import (
    _PHRASE_ALIASES,
    _likely_typo_correction,
    _spell_correct_words,
    _nominatim_suggestions,
)


class PlaceAutocorrectTests(unittest.TestCase):
    def test_common_city_typo_is_corrected(self):
        self.assertEqual(_spell_correct_words("Mathra Junction"), "Mathura Junction")

    def test_vrindavan_typo_is_corrected(self):
        self.assertEqual(_spell_correct_words("Vrindavn"), "Vrindavan")

    def test_common_landmark_phrase_alias_is_available(self):
        self.assertEqual(
            _PHRASE_ALIASES["krishan janam bhumi"],
            "Shri Krishna Janmabhoomi",
        )

    def test_provider_result_can_correct_an_unlisted_place_typo(self):
        self.assertEqual(
            _likely_typo_correction("Mathra Junction", "Mathura Junction"),
            "Mathura Junction",
        )

    def test_provider_result_can_correct_an_unlisted_landmark_typo(self):
        self.assertEqual(
            _likely_typo_correction("Vrindavn", "Vrindavan"),
            "Vrindavan",
        )

    def test_provider_result_does_not_claim_a_correction_for_exact_match(self):
        self.assertIsNone(
            _likely_typo_correction("Mathura Junction", "Mathura Junction")
        )



class NominatimAutocompleteFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_nominatim_results_are_returned_as_india_place_suggestions(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return [{
                    "lat": "27.4924",
                    "lon": "77.6737",
                    "display_name": "Mathura Junction, Mathura, Uttar Pradesh, India",
                    "address": {"country_code": "in"},
                }]

        class FakeClient:
            async def get(self, url, params):
                self.url = url
                self.params = params
                return FakeResponse()

        client = FakeClient()
        results = await _nominatim_suggestions(client, "Mathura Junction")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["source"], "Nominatim")
        self.assertIn("Mathura Junction", results[0]["label"])
        self.assertEqual(client.params["countrycodes"], "in")

class FareEndpointMatchingTests(unittest.TestCase):
    def test_geocoder_address_matches_station_reference(self):
        self.assertTrue(_place_matches(
            "Mathura Junction, Mathura, Mathura, Uttar Pradesh, India",
            "Mathura Junction Railway Station",
        ))

    def test_full_landmark_address_matches(self):
        self.assertTrue(_place_matches(
            "Shri Krishna Janmabhoomi, Mathura, Uttar Pradesh, India",
            "Shri Krishna Janmabhoomi",
        ))

    def test_common_multitoken_misspelling_matches(self):
        self.assertTrue(_place_matches(
            "shi krishn janambhoomi, Mathura, Uttar Pradesh, India",
            "Shri Krishna Janmabhoomi",
        ))

    def test_provider_suffix_does_not_break_landmark_match(self):
        self.assertTrue(_place_matches(
            "Shri Krishna Janmabhoomi Temple, Mathura, Uttar Pradesh, India",
            "Shri Krishna Janmabhoomi",
        ))

    def test_city_name_alone_is_not_enough_to_match_station(self):
        self.assertFalse(_place_matches(
            "Mathura, Uttar Pradesh, India",
            "Mathura Junction Railway Station",
        ))

    def test_wrong_landmark_does_not_match(self):
        self.assertFalse(_place_matches(
            "Mathura Junction Railway Station, Mathura, India",
            "Shri Krishna Janmabhoomi",
        ))


if __name__ == "__main__":
    unittest.main()
