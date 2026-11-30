import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from dweather import server
from dweather.geo import _fetch_host_country, city_from_candidate, search_cities
from dweather.models import City


class CandidateTests(unittest.TestCase):
    def test_country_and_state_sorting(self):
        locations = [
            {"id": i, "name": name, "country": country, "country_code": code, "admin1": state,
             "latitude": 1, "longitude": 1}
            for i, name, country, code, state in [
                (1, "York", "United States", "US", "New York"),
                (2, "Zurich", "Canada", "CA", "Ontario"),
                (3, "Albany", "United States", "US", "New York"),
                (4, "Bristol", "United Kingdom", "GB", "England"),
                (5, "Mesa", "United States", "US", "Arizona"),
                (6, "Ajax", "Canada", "CA", "Ontario"),
            ]
        ]
        def fetch(_):
            return {"results": locations}
        self.assertEqual([x["id"] for x in search_cities("x", host_country="US", fetch=fetch)], [5, 3, 1, 6, 2, 4])
        self.assertEqual([x["id"] for x in search_cities("x", host_country="CA", fetch=fetch)], [6, 2, 4, 3, 5, 1])
        self.assertEqual(_fetch_host_country(lambda _: {"country_code": "us"}), "US")
        self.assertIsNone(_fetch_host_country(lambda _: {"error": True}))
        self.assertIsNone(_fetch_host_country(lambda _: (_ for _ in ()).throw(OSError())))

    def test_search_and_selected_id(self):
        locations = [
            {
                "id": 1,
                "name": "Springfield",
                "admin1": "Illinois",
                "country": "United States",
                "latitude": 39.8,
                "longitude": -89.6,
            },
            {
                "id": 2,
                "name": "Springfield",
                "admin1": "Massachusetts",
                "country": "United States",
                "latitude": 42.1,
                "longitude": -72.6,
            },
        ]
        urls = []
        results = search_cities("Springfield", fetch=lambda url: urls.append(url) or {"results": locations})
        self.assertEqual(
            [item["name"] for item in results],
            [
                "Springfield, Illinois, United States",
                "Springfield, Massachusetts, United States",
            ],
        )
        self.assertIn("name=Springfield", urls[0])
        self.assertEqual(
            city_from_candidate(2, fetch=lambda _: locations[1]),
            City("Springfield, Massachusetts, United States", 42.1, -72.6),
        )
        with self.assertRaises(ValueError):
            city_from_candidate(1, fetch=lambda _: locations[1])
        self.assertEqual(search_cities("none", fetch=lambda _: {}), [])

    def test_api_search_does_not_write_and_choice_saves_only_selected(self):
        client = TestClient(
            server.app,
            base_url="http://localhost",
            client=("127.0.0.1", 12345),
            headers={"origin": "http://localhost", "x-dweather-session": server.session_token},
        )
        try:
            with (
                patch.object(server, "host_country", return_value="US"),
                patch.object(server, "search_cities", return_value=[{"id": 2, "name": "Springfield, Massachusetts"}]),
                patch.object(server, "save_city") as save,
            ):
                result = client.post("/api/city-search", json={"query": "Springfield"})
                self.assertEqual(result.json()["results"][0]["id"], 2)
                save.assert_not_called()
                city = City("Springfield, Massachusetts", 42.1, -72.6)
                with patch.object(server, "city_from_candidate", return_value=city) as lookup:
                    save.return_value = {"id": city.id}
                    self.assertEqual(client.post("/api/cities/choose", json={"id": 2}).status_code, 200)
                    lookup.assert_called_once_with(2)
                    save.assert_called_once_with(city)
            with (
                patch.object(server, "host_country", return_value="US"),
                patch.object(server, "search_cities", side_effect=OSError),
            ):
                self.assertEqual(client.post("/api/city-search", json={"query": "Springfield"}).status_code, 502)
        finally:
            client.close()
