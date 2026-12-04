import unittest
from functools import partial
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from dweather import server
from dweather.geo import _fetch_host_country, city_from_candidate, search_cities
from dweather.models import City


class CandidateTests(unittest.TestCase):
    def test_host_country_preference_preserves_provider_order(self):
        locations = [
            {
                "id": i, "name": name, "country": country, "country_code": code, "admin1": state,
                "latitude": 1, "longitude": 1,
            }
            for i, name, country, code, state in [
                (1, "New York", "United Kingdom", "GB", "England"),
                (2, "New York City", "United States", "US", "New York"),
                (3, "New York", "Canada", "CA", "Ontario"),
                (4, "New York", "United States", "US", "Alabama"),
                (5, "New York Mills", "United States", "US", "New York"),
            ]
        ]

        def fetch(_):
            return {"results": locations}

        for host, expected in [("US", [2, 4, 5, 1, 3]), ("CA", [3, 1, 2, 4, 5]), (None, [1, 2, 3, 4, 5])]:
            with self.subTest(host=host):
                results = search_cities("new york", host_country=host, fetch=fetch)
                self.assertEqual([item["id"] for item in results], expected)

    def test_host_country_lookup(self):
        self.assertEqual(_fetch_host_country(lambda _: {"country_code": "us"}), "US")
        self.assertIsNone(_fetch_host_country(lambda _: {"error": True}))
        self.assertIsNone(_fetch_host_country(lambda _: (_ for _ in ()).throw(OSError())))

    def test_qualifiers_filter_results_and_only_place_is_sent(self):
        locations = [
            {
                "id": i, "name": "Paris", "country": country, "country_code": code,
                "admin1": region, "admin2": district, "latitude": 1, "longitude": 1,
            }
            for i, country, code, region, district in [
                (1, "United States", "US", "Texas", "Lamar County"),
                (2, "France", "FR", "Île-de-France", "Paris"),
                (3, "United States", "US", "Kentucky", "Bourbon County"),
            ]
        ]
        cases = [
            ("  Paris , fRaNcE ", [2]),
            ("Paris, Texas", [1]),
            ("Paris, , FR, ", [2]),
            ("Paris, Lamar County, TX, US", [1]),
            ("Paris, France, Texas", []),
            ("Paris, Nevada", []),
            ("Paris, ,", [1, 3, 2]),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                fetch = Mock(return_value={"results": locations})
                results = search_cities(query, host_country="US", fetch=fetch)
                self.assertEqual([item["id"] for item in results], expected)
                fetch.assert_called_once()
                params = parse_qs(urlsplit(fetch.call_args.args[0]).query)
                self.assertEqual(params, {"name": ["Paris"], "count": ["100"], "language": ["en"]})

        fetch = Mock()
        self.assertEqual(search_cities(" , France", fetch=fetch), [])
        fetch.assert_not_called()

    def test_zip_is_sent_as_a_place_query(self):
        location = {
            "id": 1, "name": "Beverly Hills", "admin1": "California", "country_code": "US",
            "latitude": 34.07, "longitude": -118.4, "postcodes": ["90210"],
        }
        fetch = Mock(return_value={"results": [location]})
        self.assertEqual(search_cities(" 90210 ", fetch=fetch), [{"id": 1, "name": "Beverly Hills, California"}])
        self.assertEqual(parse_qs(urlsplit(fetch.call_args.args[0]).query)["name"], ["90210"])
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

    def test_api_conflicting_qualifier_returns_no_candidate(self):
        location = {"id": 1, "name": "Paris", "admin1": "Texas", "country_code": "US", "latitude": 1, "longitude": 1}
        search = partial(search_cities, fetch=lambda _: {"results": [location]})
        with (
            TestClient(
                server.app,
                base_url="http://localhost",
                client=("127.0.0.1", 12345),
                headers={"origin": "http://localhost", "x-dweather-session": server.session_token},
            ) as client,
            patch.object(server, "host_country", return_value="US"),
            patch.object(server, "search_cities", search),
            patch.object(server, "save_city") as save,
        ):
            result = client.post("/api/city-search", json={"query": "Paris, France"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), {"results": []})
            for invalid_query in ("   ", "a" * 201):
                self.assertEqual(client.post("/api/city-search", json={"query": invalid_query}).status_code, 400)
            save.assert_not_called()
