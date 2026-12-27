"""Regression tests for matching geocoder labels to researched fare endpoints."""

import unittest

from backend.main import _place_matches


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
