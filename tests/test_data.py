import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from dweather.cache import Cache
from dweather.config import Config, FutureConfigVersion, load_config, save_config
from dweather.geo import guess_city, resolve_city
from dweather.models import City
from dweather.visual_crossing import cached_timeline, filter_alerts, normalize, timeline


class DataTests(unittest.TestCase):
    def test_pressure_change_uses_only_observed_values_near_three_hours(self):
        data = {"latitude": 1, "longitude": 2,
                "currentConditions": {"pressure": 1010, "datetimeEpoch": 20000},
                "days": [{"hours": [
                    {"datetimeEpoch": 9200, "pressure": 1012, "source": "obs"},
                    {"datetimeEpoch": 9300, "pressure": 999, "source": "fcst"},
                    {"datetimeEpoch": 1000, "pressure": 980, "source": "obs"},
                ]}]}
        self.assertEqual(normalize(data).current.pressure_change_3h, -2)
        data["days"][0]["hours"][0]["source"] = "fcst"
        self.assertIsNone(normalize(data).current.pressure_change_3h)
        data["currentConditions"]["datetimeEpoch"] = None
        self.assertIsNone(normalize(data).current.pressure_change_3h)

    def test_config_round_trip_and_no_secrets(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            city = City("Seattle", 47.6, -122.3)
            config = Config(cities=[city], home_city=city.id)
            save_config(path, config)
            self.assertEqual(load_config(path), config)
            self.assertNotIn("key", path.read_text().lower())
            config.refresh_minutes = 0
            with self.assertRaises(ValueError):
                save_config(path, config)
            self.assertEqual(load_config(path).refresh_minutes, 60)

    def test_retired_font_preference_does_not_reset_other_settings(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"font": "brand", "theme": "dark", "refresh_minutes": 30}), encoding="utf-8")
            config = load_config(path)
            self.assertEqual((config.theme, config.refresh_minutes), ("dark", 30))
            self.assertFalse(path.with_name("config.json.bad").exists())

    def test_old_request_cannot_restore_failure_after_key_change(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            generation = cache.credential_generation
            cache.credentials_changed()
            cache.record_failure("x", generation, 123, "HTTP 401")
            self.assertNotIn("x", cache.failures)
            cache.record_failure("x", cache.credential_generation, 123, "offline")
            self.assertEqual(cache.failures["x"], (123, "offline"))

    def test_cache_expiry_and_stale_fallback(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory), ttl_seconds=60)
            cache.put("x", {"temp": 55}, now=100)
            self.assertFalse(cache.get("x", now=159).stale)
            self.assertTrue(cache.get("x", now=160).stale)
            cache.put("timeline:imperial:47.600000,-122.300000", {"old": True}, now=1)

            def fail(_url):
                raise OSError("offline")

            entry = cached_timeline(City("Seattle", 47.6, -122.3), "imperial", cache, api_key="secret", fetch=fail)
            self.assertTrue(entry.stale)
            self.assertEqual(entry.data, {"old": True})
            cache.clear()
            self.assertIsNone(cache.get("x"))

    def test_cache_recovers_from_decoder_limits(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            for raw in ("[" * 3000 + "]" * 3000, "9" * 5000):
                cache._path("x").write_text(raw, encoding="utf-8")
                self.assertIsNone(cache.get("x"))
                cache.put("x", {"ok": True})
                self.assertEqual(cache.get("x").data, {"ok": True})

    def test_corrupt_cache_can_be_refreshed(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            path = cache._path("x")
            for stamp in ("NaN", "Infinity", 10**400):
                path.write_text(json.dumps({"updated_at": stamp, "data": {}}), encoding="utf-8")
                self.assertIsNone(cache.get("x"))
            path.write_bytes(b"\xff")
            cache.put("x", {"fresh": True})
            self.assertEqual(cache.get("x").data, {"fresh": True})
            with self.assertRaises(ValueError):
                cache.put("x", {}, now=float("nan"))

    def test_cache_preserves_legacy_backup_and_rejects_newer_versions(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            path = cache._path("x")
            old = '{"updated_at":1,"data":{"old":true}}'
            path.write_text(old, encoding="utf-8")
            cache.put("x", {"new": True}, now=2)
            self.assertEqual(path.with_suffix(".json.premigration").read_text(encoding="utf-8"), old)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 1)
            newer = '{"version":2,"updated_at":1,"data":{}}'
            path.write_text(newer, encoding="utf-8")
            self.assertIsNone(cache.get("x"))
            with self.assertRaises(ValueError):
                cache.put("x", {})
            self.assertEqual(path.read_text(encoding="utf-8"), newer)

    def test_cache_reuses_known_write_but_checks_external_replacement(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            entry = cache._path("x")
            entry.write_text('{"version": 1, "updated_at": 1, "data": {}}', encoding="utf-8")
            with patch.object(Path, "read_text", autospec=True, side_effect=Path.read_text) as read_text:
                cache.put("x", {}, now=1)
                cache.put("x", {}, now=2)
                read_text.assert_called_once_with(entry, encoding="utf-8")

            original = entry.stat()
            newer = entry.read_text(encoding="utf-8").replace('"version": 1', '"version": 2')
            replacement = entry.with_suffix(".replacement")
            replacement.write_text(newer, encoding="utf-8")
            os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
            replacement.replace(entry)
            self.assertEqual((entry.stat().st_size, entry.stat().st_mtime_ns),
                             (original.st_size, original.st_mtime_ns))
            with self.assertRaisesRegex(ValueError, "newer dWeather version"):
                cache.put("x", {})
            self.assertEqual(entry.read_text(encoding="utf-8"), newer)

    def test_cache_checks_files_after_directory_change_deletion_and_clear(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = Cache(root)
            cache.put("x", {})
            cache.directory = root / "other"
            cache.directory.mkdir()
            path = cache._path("x")
            newer = '{"version":2,"updated_at":1,"data":{}}'
            path.write_text(newer, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "newer dWeather version"):
                cache.put("x", {})
            path.unlink()
            cache.put("x", {"after_deletion": True})
            self.assertEqual(cache.get("x").data, {"after_deletion": True})
            cache.clear()
            path.write_text(newer, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "newer dWeather version"):
                cache.put("x", {})

    def test_timeline_encodes_location_and_units(self):
        urls = []
        timeline("New York, NY", "metric", api_key="secret", fetch=lambda url: urls.append(url) or {})
        self.assertIn("New%20York%2C%20NY", urls[0])
        query = parse_qs(urlsplit(urls[0]).query)
        self.assertEqual(query["unitGroup"], ["metric"])
        self.assertEqual(query["key"], ["secret"])

    def test_mapping_optional_data(self):
        data = {
            "resolvedAddress": "Seattle",
            "latitude": 47.6,
            "longitude": -122.3,
            "days": [{"datetime": "2026-11-19", "tempmax": 55, "hours": [{"datetime": "12:00:00", "temp": 50}]}],
        }
        result = normalize(data)
        self.assertEqual(result.days[0].hours[0].temperature, 50)
        self.assertEqual(result.days[0].high, 55)
        self.assertEqual(result.alerts, [])
        self.assertIsNone(result.days[0].sunrise)

    def test_sun_sky_values_are_normalized_and_invalid_values_omitted(self):
        data = {"latitude": 1, "longitude": 2, "currentConditions": {"dew": 46, "cloudcover": 72},
                "days": [{"datetime": "2026-11-19", "moonphase": 0.75}]}
        result = normalize(data)
        self.assertEqual((result.current.dew_point, result.current.cloud_cover, result.days[0].moon_phase),
                         (46, 72, 0.75))
        data["currentConditions"] = {"dew": True, "cloudcover": 101}
        data["days"][0]["moonphase"] = -0.1
        result = normalize(data)
        self.assertIsNone(result.current.dew_point)
        self.assertIsNone(result.current.cloud_cover)
        self.assertIsNone(result.days[0].moon_phase)

    def test_location_guess_and_resolution(self):
        guess = guess_city(
            fetch=lambda _: {
                "city": "Seattle",
                "region": "WA",
                "country_name": "US",
                "latitude": 47.6,
                "longitude": -122.3,
            }
        )
        self.assertEqual(guess.name, "Seattle, WA, US")
        self.assertIsNone(guess_city(fetch=lambda _: {"error": True}))
        city = resolve_city("Seattle", api_key="test", fetch=lambda _: {"latitude": 47.6, "longitude": -122.3})
        self.assertEqual(city.name, "Seattle")

    def test_zip_names_use_optional_lookup_and_fall_back_without_changing_coordinates(self):
        data = {"resolvedAddress": "98101, USA", "latitude": 47.6, "longitude": -122.3}
        city = resolve_city(
            "98101", api_key="test", fetch=lambda _: data,
            zip_fetch=lambda _: {"places": [{"place name": "Seattle", "state abbreviation": "WA"}]},
        )
        self.assertEqual(city, City("Seattle, WA", 47.6, -122.3))

        def offline(_):
            raise OSError("offline")

        for query in ("98101", "Seattle"):
            self.assertEqual(resolve_city(query, api_key="test", fetch=lambda _: data, zip_fetch=offline).name,
                             "98101, USA")
        from dweather.geo import fetch_zip

        with patch("dweather.geo.fetch_json", return_value={}) as lookup:
            fetch_zip("https://api.zippopotam.us/us/98101")
            lookup.assert_called_once_with("https://api.zippopotam.us/us/98101", timeout=3)

    def test_bad_config_is_backed_up(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(load_config(path, repair=True), Config())
            self.assertEqual(path.with_name("config.json.bad").read_text(), "{broken")
            path.write_text('{"cities":[{"name":"X","latitude":"bad","longitude":0}]}')
            self.assertEqual(load_config(path, repair=True), Config())
            self.assertTrue(path.with_name("config.json.bad.1").exists())

    def test_legacy_migration_is_backed_up_and_future_version_is_not_overwritten(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            original = '{"theme":"dark"}'
            path.write_text(original, encoding="utf-8")
            self.assertEqual(load_config(path).theme, "dark")
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            config = load_config(path, repair=True)
            self.assertEqual(path.with_name("config.json.premigration").read_text(encoding="utf-8"), original)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 1)
            path.write_text('{"version":2}', encoding="utf-8")
            with self.assertRaises(FutureConfigVersion):
                load_config(path, repair=True)
            with self.assertRaises(FutureConfigVersion):
                save_config(path, config)
            self.assertEqual(path.read_text(encoding="utf-8"), '{"version":2}')

    def test_invalid_existing_settings_are_not_overwritten_by_save(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            original = '{"version":1,"refresh_minutes":2}'
            path.write_text(original, encoding="utf-8")
            with self.assertRaises(ValueError):
                save_config(path, Config())
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_saving_legacy_settings_first_creates_migration_backup(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            original = '{"theme":"dark"}'
            path.write_text(original, encoding="utf-8")
            settings = load_config(path)
            settings.units = "metric"
            save_config(path, settings)
            self.assertEqual(path.with_name("config.json.premigration").read_text(encoding="utf-8"), original)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["units"], "metric")

    def test_legacy_home_city_migration(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            cities = [
                {"name": "Springfield", "latitude": 1, "longitude": 2},
                {"name": "Springfield", "latitude": 3, "longitude": 4},
            ]
            for count, name, expected in [
                (0, "Missing", None),
                (1, "Springfield", "1.000000,2.000000"),
                (2, "Springfield", "1.000000,2.000000"),
                (2, "Missing", "1.000000,2.000000"),
            ]:
                path.write_text(json.dumps({"cities": cities[:count], "home_city": name}))
                config = load_config(path)
                self.assertEqual(len(config.cities), count)
                self.assertEqual(config.home_city, expected)

    def test_key_errors_and_http_error_are_safe(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "API_KEY"):
            timeline("Seattle")
        with self.assertRaisesRegex(ValueError, "units"):
            timeline("Seattle", "invalid", api_key="x")

        def fail(url):
            raise HTTPError(url, 401, "Unauthorized", {}, None)

        with self.assertRaises(RuntimeError) as caught:
            timeline("Seattle", api_key="secret", fetch=fail)
        self.assertEqual(str(caught.exception), "Weather service returned HTTP 401")
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn("secret", str(caught.exception))

    def test_cache_hit_force_and_coordinate_identity(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            calls = []

            def fetch(url):
                calls.append(url)
                return {"count": len(calls)}

            first = City("Springfield", 1.0, 2.0)
            cached_timeline(first, "imperial", cache, api_key="x", fetch=fetch)
            cached_timeline(City("Other name", 1.0, 2.0), "imperial", cache, api_key="x", fetch=fetch)
            self.assertEqual(len(calls), 1)
            cached_timeline(first, "imperial", cache, force=True, api_key="x", fetch=fetch)
            self.assertEqual(len(calls), 2)
            self.assertIn("1.000000%2C2.000000", calls[0])
            cache._path("bad").write_text("bad")
            self.assertIsNone(cache.get("bad"))

    def test_hour_date_alerts_and_missing_coordinates(self):
        data = {
            "latitude": 1,
            "longitude": 2,
            "days": [{"datetime": "2026-11-19", "hours": [{"datetime": "23:00:00", "datetimeEpoch": 10}]}],
            "alerts": [{"event": "Flood", "headline": "Flood warning", "endsEpoch": 2000000000}],
        }
        result = normalize(data)
        self.assertEqual(result.days[0].hours[0].time, "2026-11-19T23:00:00")
        self.assertEqual(result.days[0].hours[0].epoch, 10)
        self.assertEqual(filter_alerts(result.alerts, ["flood"]), [])
        self.assertEqual(result.alerts[0].ends_epoch, 2000000000)
        with self.assertRaises(KeyError):
            normalize({})

    def test_backoff_and_lightweight_location_lookup(self):
        with TemporaryDirectory() as directory:
            cache = Cache(Path(directory))
            city = City("A", 1.0, 2.0)
            calls = []

            def fail(url):
                calls.append(url)
                raise OSError("offline")

            for _ in range(2):
                with self.assertRaises((OSError, RuntimeError)):
                    cached_timeline(city, "imperial", cache, api_key="x", fetch=fail)
            self.assertEqual(len(calls), 1)
        urls = []
        resolve_city("Seattle", api_key="x", fetch=lambda url: urls.append(url) or {"latitude": 1, "longitude": 2})
        self.assertIn("/today?", urls[0])
        self.assertEqual(parse_qs(urlsplit(urls[0]).query)["elements"], ["datetime"])


if __name__ == "__main__":
    unittest.main()
