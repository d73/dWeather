import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from dotenv import dotenv_values
from dotenv import set_key as write_dotenv_key
from fastapi.testclient import TestClient

from dweather import server
from dweather.cache import Cache, CacheEntry
from dweather.config import Config, ConfigSnapshot, ProviderCredentials, save_config
from dweather.layout_profiles import read_profile
from dweather.models import City


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.root_patch = patch.object(server, "ROOT", self.root)
        self.config_path_patch = patch.object(server, "CONFIG_PATH", self.root / "config.json")
        self.cache_patch = patch.object(server, "cache", Cache(self.root / "cache"))
        self.credentials_patch = patch.object(server, "credentials", ProviderCredentials())
        self.credentials_patch.start()
        self.root_patch.start()
        self.config_path_patch.start()
        self.cache_patch.start()
        self.client = TestClient(
            server.app,
            base_url="http://localhost",
            client=("127.0.0.1", 12345),
            headers={"origin": "http://localhost", "x-dweather-session": server.session_token},
        )

    def tearDown(self):
        self.client.close()
        self.credentials_patch.stop()
        self.cache_patch.stop()
        self.config_path_patch.stop()
        self.root_patch.stop()
        self.directory.cleanup()

    def test_city_settings_and_weather(self):
        payload = {
            "resolvedAddress": "Seattle",
            "latitude": 47.6,
            "longitude": -122.3,
            "days": [{"datetime": "2026-11-19", "tempmax": 55, "tempmin": 44}],
            "currentConditions": {"temp": 50},
            "alerts": [],
        }
        with patch.object(server, "resolve_city", return_value=City("Seattle", 47.6, -122.3)):
            self.assertEqual(self.client.post("/api/cities", json={"query": "Seattle"}).status_code, 200)
        with patch.object(server, "cached_timeline") as fetch:
            fetch.return_value.data = payload
            fetch.return_value.updated_at = 100
            fetch.return_value.stale = False
            fetch.return_value.error = None
            result = self.client.post("/api/weather/47.600000,-122.300000/refresh", json={})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["weather"]["current"]["temperature"], 50)
        self.assertEqual(self.client.post("/api/settings", json={"units": "metric"}).status_code, 200)
        self.assertEqual(self.client.get("/api/config").json()["units"], "metric")
        self.assertEqual(self.client.post("/api/settings", json={"theme": "system"}).status_code, 200)
        self.assertEqual(self.client.get("/api/config").json()["theme"], "system")
        self.assertEqual(self.client.post("/api/settings", json={"units": "bad"}).status_code, 400)

    def test_bootstrap_uses_shipped_and_personal_layouts_from_project(self):
        project = self.root / "project"
        shipped = project / "config" / "layouts"
        personal = shipped / "personal"
        personal.mkdir(parents=True)
        default = read_profile(server.PROJECT_ROOT / "config" / "layouts" / "default.json")
        (shipped / "default.json").write_text(json.dumps(default), encoding="utf-8")
        with patch.object(server, "PROJECT_ROOT", project):
            self.assertEqual(self.client.get("/api/bootstrap").json()["layout_profiles"], [default])
            override = {**default, "profile": "Personal default"}
            alternate = {**default, "profile": "Alternate"}
            (personal / "default.json").write_text(json.dumps(override), encoding="utf-8")
            (personal / "other.json").write_text(json.dumps(alternate), encoding="utf-8")
            self.assertEqual(self.client.get("/api/bootstrap").json()["layout_profiles"], [override, alternate])

    def test_weather_background_setting_validation_and_persistence(self):
        self.assertEqual(self.client.get("/api/bootstrap").json()["config"]["weather_background"], "cards")
        for mode in ("off", "cards", "page"):
            self.assertEqual(self.client.post("/api/settings", json={"weather_background": mode}).status_code, 200)
            self.assertEqual(self.client.get("/api/config").json()["weather_background"], mode)
            self.assertEqual(self.client.get("/api/bootstrap").json()["config"]["weather_background"], mode)
        for invalid in ("wrong", None, [], 3):
            self.assertEqual(self.client.post("/api/settings", json={"weather_background": invalid}).status_code, 400)
            self.assertEqual(self.client.get("/api/config").json()["weather_background"], "page")

    def test_background_settings_control_idle_timeout(self):
        self.assertEqual(self.client.get("/api/config").json()["idle_shutdown_minutes"], 60)
        with patch.object(server.importlib.util, "find_spec", return_value=object()):
            for key in ("background_refresh", "warning_notifications"):
                self.assertEqual(self.client.post("/api/settings", json={key: True}).json()["idle_shutdown_minutes"], 0)
                self.assertEqual(
                    self.client.post("/api/settings", json={"idle_shutdown_minutes": 15}).json()[
                        "idle_shutdown_minutes"
                    ],
                    0,
                )
                self.assertEqual(
                    self.client.post("/api/settings", json={key: False}).json()["idle_shutdown_minutes"], 60
                )
            self.client.post("/api/settings", json={"background_refresh": True, "warning_notifications": True})
            self.assertEqual(
                self.client.post("/api/settings", json={"background_refresh": False}).json()["idle_shutdown_minutes"], 0
            )
            self.assertEqual(
                self.client.post("/api/settings", json={"warning_notifications": False}).json()[
                    "idle_shutdown_minutes"
                ],
                60,
            )

    def test_reordering_requires_exact_current_city_set(self):
        a, b = City("A", 1, 2), City("B", 3, 4)
        for city in (a, b):
            with patch.object(server, "resolve_city", return_value=city):
                self.client.post("/api/cities", json={"query": city.name})
        self.assertEqual(self.client.post("/api/cities/reorder", json={"ids": [b.id, a.id]}).status_code, 200)
        result = self.client.get("/api/config").json()
        self.assertEqual([c["id"] for c in result["cities"]], [b.id, a.id])
        self.assertEqual(result["home_city"], a.id)
        self.assertEqual(self.client.post("/api/cities/reorder", json={"ids": [a.id, a.id]}).status_code, 409)
        self.assertEqual(self.client.post("/api/cities/reorder", json={"ids": [a.id]}).status_code, 409)
        self.assertEqual([c["id"] for c in self.client.get("/api/config").json()["cities"]], [b.id, a.id])

    def test_home_city_moves_first_and_bootstrap_uses_its_cached_weather(self):
        a, b, c = City("A", 1, 2), City("B", 3, 4), City("C", 5, 6)
        for city in (a, b, c):
            with patch.object(server, "resolve_city", return_value=city):
                self.client.post("/api/cities", json={"query": city.name})
        self.assertEqual(self.client.post("/api/settings", json={"selected_city": b.id}).status_code, 200)
        self.assertEqual(self.client.post("/api/settings", json={"home_city": c.id}).status_code, 200)
        config = self.client.get("/api/config").json()
        self.assertEqual([city["id"] for city in config["cities"]], [c.id, a.id, b.id])
        self.assertEqual(config["selected_city"], b.id)
        for city, temp in ((b, 51), (c, 72)):
            server.cache.put(f"timeline:imperial:{city.id}", {
                "latitude": city.latitude, "longitude": city.longitude,
                "currentConditions": {"temp": temp}, "days": [],
            })
        self.assertEqual(self.client.get("/api/bootstrap").json()["weather"]["weather"]["current"]["temperature"], 72)

    def test_readings_are_cache_only_and_report_staleness(self):
        a, b = City("A", 1, 2), City("B", 3, 4)
        for city in (a, b):
            with patch.object(server, "resolve_city", return_value=city):
                self.client.post("/api/cities", json={"query": city.name})
        server.cache.put(
            f"timeline:imperial:{a.id}",
            {"resolvedAddress": "A", "latitude": 1, "longitude": 2, "currentConditions": {"temp": 50}, "days": []},
            now=1,
        )
        with patch.object(server, "cached_timeline", side_effect=AssertionError("network fetch")):
            result = self.client.get("/api/readings")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["readings"][a.id]["current"]["temperature"], 50)
        self.assertTrue(result.json()["readings"][a.id]["stale"])
        self.assertNotIn(b.id, result.json()["readings"])
        with patch.object(server, "cached_timeline", side_effect=AssertionError("network fetch")):
            initial = self.client.get("/api/bootstrap")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.json()["config"]["home_city"], a.id)
        self.assertEqual(initial.json()["weather"]["weather"]["current"]["temperature"], 50)
        self.assertTrue(initial.json()["weather"]["stale"])

    def test_cached_weather_readings_and_bootstrap_keep_their_response_fields(self):
        first, second = City("First", 1, 2), City("Second", 3, 4)
        for city in (first, second):
            with patch.object(server, "guess_city", return_value=city):
                self.client.post("/api/location", json={})
        self.client.post("/api/settings", json={
            "selected_city": second.id, "refresh_minutes": 15,
            "ignore_warning_words": ["flood"], "show_warnings": False,
        })
        for city, updated_at in ((first, 1000), (second, 1001)):
            server.cache.put(f"timeline:imperial:{city.id}", {
                "resolvedAddress": city.name, "latitude": city.latitude, "longitude": city.longitude,
                "timezone": "UTC", "currentConditions": {"temp": 50, "icon": "rain"},
                "alerts": [{"event": "Flood Watch"}, {"event": "Wind Advisory"}],
            }, now=updated_at)
        with (
            patch("dweather.cache.time.time", return_value=1900),
            patch.object(server, "cached_timeline", side_effect=AssertionError("provider fetch")),
            patch.object(server, "artwork_for", return_value={"fixture": "artwork"}),
        ):
            weather = self.client.get(f"/api/weather/{first.id}")
            readings = self.client.get("/api/readings")
            bootstrap = self.client.get("/api/bootstrap")
        for response in (weather, readings, bootstrap):
            self.assertEqual(response.status_code, 200)
        content = weather.json()
        self.assertEqual(set(content), {"weather", "updated_at", "stale", "error"})
        self.assertEqual(content["updated_at"], 1000)
        self.assertTrue(content["stale"])
        self.assertIsNone(content["error"])
        self.assertEqual(content["weather"]["artwork"], {"fixture": "artwork"})
        self.assertEqual([alert["event"] for alert in content["weather"]["alerts"]], ["Wind Advisory"])
        self.assertEqual(list(readings.json()["readings"]), [first.id, second.id])
        self.assertEqual(readings.json()["readings"][first.id], {
            "current": content["weather"]["current"], "timezone": "UTC", "stale": True,
        })
        self.assertFalse(readings.json()["readings"][second.id]["stale"])
        initial = bootstrap.json()
        self.assertEqual(set(initial), {
            "config", "token", "dismissals", "paths", "readings", "weather", "layout_profiles",
        })
        self.assertEqual(initial["token"], server.session_token)
        self.assertEqual(initial["config"]["selected_city"], second.id)
        self.assertEqual(initial["readings"], readings.json()["readings"])
        self.assertEqual(initial["weather"], content)

    def test_weather_refresh_reports_provider_failure_with_filtered_weather(self):
        city = City("First", 1, 2)
        with patch.object(server, "guess_city", return_value=city):
            self.client.post("/api/location", json={})
        self.client.post("/api/settings", json={"ignore_warning_words": ["flood"]})
        entry = CacheEntry({
            "latitude": 1, "longitude": 2, "currentConditions": {"temp": 45},
            "alerts": [{"event": "Flood Watch"}, {"event": "Wind Advisory"}],
        }, 100, True, "Weather service returned HTTP 403")
        with (
            patch.object(server, "cached_timeline", return_value=entry) as fetch,
            patch.object(server, "background_worker") as worker,
            patch.object(server, "artwork_for", return_value={"fixture": "artwork"}),
        ):
            response = self.client.post(f"/api/weather/{city.id}/refresh", json={"force": True})
        self.assertEqual(response.status_code, 200)
        content = response.json()
        self.assertEqual(set(content), {"weather", "updated_at", "stale", "error"})
        self.assertEqual(content["updated_at"], 100)
        self.assertTrue(content["stale"])
        self.assertIn("E_AUTH", content["error"])
        self.assertEqual([alert["event"] for alert in content["weather"]["alerts"]], ["Wind Advisory"])
        self.assertEqual(content["weather"]["artwork"], {"fixture": "artwork"})
        self.assertTrue(fetch.call_args.kwargs["force"])
        worker.wake.assert_called_once()

    def test_location_reuses_nearby_city_and_leaves_order_and_selection_intact(self):
        first, second = City("Original", 1, 2), City("Other", 3, 4)
        with patch.object(server, "guess_city", return_value=first):
            initial = self.client.post("/api/location", json={}).json()
        with patch.object(server, "resolve_city", return_value=second):
            self.client.post("/api/cities", json={"query": second.name})
        self.client.post("/api/settings", json={"selected_city": second.id})
        with patch.object(server, "guess_city", return_value=City("Alternate Name", 1.01, 2.01)):
            result = self.client.post("/api/location", json={})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), initial)
        config = self.client.get("/api/config").json()
        self.assertEqual(config["home_city"], first.id)
        self.assertEqual(config["selected_city"], second.id)
        self.assertEqual([city["id"] for city in config["cities"]], [first.id, second.id])

    def test_bootstrap_and_rendered_tile_use_one_config_snapshot_per_response(self):
        first, second = City("Original", 1, 2), City("Other", 3, 4)
        old = Config(cities=[first], home_city=first.id, tile_backdrop=False)
        new = Config(cities=[second], home_city=second.id, units="metric")
        for current, city in ((old, first), (new, second)):
            server.cache.put(f"timeline:{current.units}:{city.id}", {
                "resolvedAddress": city.name, "latitude": city.latitude, "longitude": city.longitude,
                "currentConditions": {"conditions": "Rain", "icon": "rain", "temp": 45},
            })
        snapshots = [ConfigSnapshot(old), ConfigSnapshot(new)]
        with patch.object(server, "read_config_snapshot", side_effect=snapshots) as read:
            initial = self.client.get("/api/bootstrap").json()
        read.assert_called_once()
        self.assertEqual(initial["config"]["home_city"], first.id)
        self.assertEqual(list(initial["readings"]), [first.id])
        self.assertEqual(initial["weather"]["weather"]["city"]["name"], first.name)
        with patch.object(server, "load_config", side_effect=[old, new]):
            rendered = self.client.get("/api/tile/rendered")
        self.assertEqual(rendered.status_code, 200)
        self.assertIn(first.name, rendered.json()["xml"])
        self.assertNotIn(second.name, rendered.json()["xml"])
        self.assertNotIn('placement="background"', rendered.json()["xml"])

    def replace_file_preserving_mtime(self, path: Path, text: str):
        stat = path.stat()
        replacement = path.with_suffix(".replacement")
        replacement.write_text(text, encoding="utf-8")
        self.assertEqual(replacement.stat().st_size, stat.st_size)
        os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        os.replace(replacement, path)

    def test_same_tick_in_place_config_edit(self):
        path = self.root / "config.json"
        path.write_text('{"idle_shutdown_minutes":0}', encoding="utf-8")
        stamp = path.stat().st_mtime_ns
        self.assertEqual(server.idle_timeout_seconds(path), 0)
        path.write_text('{"idle_shutdown_minutes":5}', encoding="utf-8")
        os.utime(path, ns=(stamp, stamp))
        self.assertEqual(server.idle_timeout_seconds(path), 300)

    def test_config_cache_reads_once_and_detects_same_size_same_mtime_replacement(self):
        path = self.root / "config.json"
        save_config(path, Config(theme="dark", ignore_warning_words=["Wind"]))
        with patch("dweather.config.json.load", wraps=server.json.load) as load:
            self.assertEqual(self.client.get("/api/bootstrap").json()["config"]["theme"], "dark")
            self.assertEqual(self.client.get("/api/config").json()["theme"], "dark")
            edited = server.read_config()
            edited.ignore_warning_words.append("Flood")
            self.assertEqual(server.read_config().ignore_warning_words, ["Wind"])
            self.assertEqual(load.call_count, 1)
            self.replace_file_preserving_mtime(path, path.read_text(encoding="utf-8").replace(
                '"theme": "dark"', '"theme": "oops"'
            ))
            fallback = self.client.get("/api/config").json()
            self.assertEqual(fallback["theme"], "system")
            self.assertIn("E_CONFIG_CORRUPT", fallback["config_notice"])
            self.assertEqual(load.call_count, 2)
            self.assertFalse((self.root / "config.json.bad").exists())
            self.replace_file_preserving_mtime(path, path.read_text(encoding="utf-8").replace(
                '"version": 1', '"version": 9'
            ))
            newer = self.client.get("/api/config")
            self.assertEqual(newer.status_code, 409)
            self.assertIn("E_CONFIG_NEWER", newer.text)
            self.assertEqual(load.call_count, 3)

    def test_config_notice_and_env_invalidate_independently(self):
        config_path = self.root / "config.json"
        save_config(config_path, Config())
        env_path = server.credential_path(self.root)
        env_path.parent.mkdir()
        env_path.write_text("VISUAL_CROSSING_API_KEY=  \n", encoding="utf-8")
        with (
            patch.object(Path, "glob", autospec=True, side_effect=Path.glob) as glob,
            patch("dweather.config.dotenv_values", wraps=dotenv_values) as dotenv,
        ):
            self.assertFalse(self.client.get("/api/config").json()["api_key_file_set"])
            self.assertIsNone(self.client.get("/api/config").json()["config_notice"])
            self.assertEqual((glob.call_count, dotenv.call_count), (2, 1))
            backup = self.root / "config.json.bad"
            backup.touch()
            newer = config_path.stat().st_mtime_ns + 2_000_000_000
            os.utime(backup, ns=(newer, newer))
            self.assertIn(backup.name, self.client.get("/api/config").json()["config_notice"])
            self.assertEqual((glob.call_count, dotenv.call_count), (4, 1))
            older = config_path.stat().st_mtime_ns - 2_000_000_000
            os.utime(backup, ns=(older, older))
            self.assertIsNone(self.client.get("/api/config").json()["config_notice"])
            self.assertEqual((glob.call_count, dotenv.call_count), (4, 1))
            self.replace_file_preserving_mtime(env_path, "VISUAL_CROSSING_API_KEY=ab\n")
            self.assertTrue(self.client.get("/api/config").json()["api_key_file_set"])
            self.assertEqual(dotenv.call_count, 2)

    def test_forecast_cache_reuses_normalization_until_write_replacement_or_clear(self):
        city = City("Original", 1, 2)
        save_config(self.root / "config.json", Config(cities=[city], home_city=city.id, refresh_minutes=15))
        key = f"timeline:imperial:{city.id}"
        data = {"latitude": 1, "longitude": 2, "currentConditions": {"temp": 52}}
        server.cache.put(key, data, now=100)
        with (
            patch.object(server, "normalize", wraps=server.normalize) as normalize,
            patch("dweather.cache.time.time", return_value=999) as clock,
        ):
            first = self.client.get("/api/bootstrap").json()
            self.assertEqual(first["weather"]["weather"]["current"]["temperature"], 52)
            self.assertFalse(first["readings"][city.id]["stale"])
            clock.return_value = 1000
            self.assertTrue(self.client.get("/api/readings").json()["readings"][city.id]["stale"])
            self.assertEqual(normalize.call_count, 1)
            path = server.cache._path(key)
            self.replace_file_preserving_mtime(
                path, path.read_text(encoding="utf-8").replace('"temp": 52', '"temp": 53')
            )
            updated = self.client.get("/api/bootstrap").json()
            self.assertEqual(updated["weather"]["weather"]["current"]["temperature"], 53)
            self.assertEqual(updated["readings"][city.id]["current"]["temperature"], 53)
            self.assertEqual(normalize.call_count, 2)
            server.cache.put(key, data, now=999)
            self.assertEqual(self.client.get("/api/readings").json()["readings"][city.id]["current"]["temperature"], 52)
            self.assertEqual(normalize.call_count, 3)
            self.assertEqual(self.client.post("/api/cache/clear").status_code, 200)
            cleared = self.client.get("/api/bootstrap").json()
            self.assertIsNone(cleared["weather"])
            self.assertEqual(cleared["readings"], {})
            self.assertEqual(normalize.call_count, 3)
            server.cache.put(key, data, now=1000)
            self.client.get("/api/bootstrap")
            self.assertEqual(normalize.call_count, 4)

    def test_request_ttl_does_not_replace_the_shared_cache_default(self):
        city = City("Original", 1, 2)
        with patch.object(server, "guess_city", return_value=city):
            self.client.post("/api/location", json={})
        self.client.post("/api/settings", json={"refresh_minutes": 15})
        server.cache.put(f"timeline:imperial:{city.id}", {"latitude": 1, "longitude": 2}, now=1000)
        with patch("dweather.cache.time.time", return_value=1900):
            self.assertTrue(self.client.get(f"/api/weather/{city.id}").json()["stale"])
            self.assertFalse(server.cache.get(f"timeline:imperial:{city.id}").stale)

    def test_local_guard(self):
        self.assertEqual(self.client.get("/", headers={"host": "evil.example"}).status_code, 403)
        self.assertEqual(
            self.client.post("/api/cache/clear", headers={"origin": "https://evil.example"}).status_code, 403
        )
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(
            self.client.get("/", headers={"host": "localhost:8766", "origin": "http://localhost:8766"}).status_code, 200
        )
        self.assertEqual(self.client.post("/api/settings", json={"unknown": 1}).status_code, 400)
        self.assertEqual(self.client.get("/api/weather/999").status_code, 404)
        self.assertEqual(self.client.get("/").headers["x-content-type-options"], "nosniff")

    def test_loopback_skips_lan_discovery_but_keeps_all_guards(self):
        with patch.object(server, "lan_addresses", return_value=["192.168.1.5"]) as addresses:
            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.headers["x-content-type-options"], "nosniff")
            self.assertIn("E_ORIGIN", self.client.get("/api/health", headers={"origin": "https://other"}).text)
            self.assertIn("E_SESSION", self.client.post("/api/cache/clear", headers={"x-dweather-session": ""}).text)
            untrusted = TestClient(server.app, base_url="http://localhost", client=("8.8.8.8", 123))
            try:
                self.assertIn("E_HOST", untrusted.get("/api/health").text)
            finally:
                untrusted.close()
            addresses.assert_not_called()
            result = self.client.get(
                "/api/health", headers={"host": "192.168.1.5", "origin": "http://192.168.1.5"}
            )
            self.assertEqual(result.status_code, 200)
            addresses.assert_called_once()

    def test_lan_guard(self):
        with patch.object(server, "lan_addresses", return_value=["192.168.1.10"]):
            with TestClient(server.app, base_url="http://192.168.1.10:8766", client=("192.168.1.20", 1234)) as lan:
                self.assertEqual(lan.get("/api/bootstrap").status_code, 200)
                self.assertEqual(lan.get("/", headers={"host": "evil.example"}).status_code, 403)
                self.assertEqual(lan.get("/", headers={"host": "192.168.1.11"}).status_code, 403)
                result = lan.post("/api/settings", json={}, headers={"origin": "http://evil.example"})
                self.assertEqual(result.status_code, 403)
            with TestClient(server.app, base_url="http://192.168.1.10:8766", client=("8.8.8.8", 1234)) as public:
                self.assertEqual(public.get("/").status_code, 403)

    def test_saved_key_reveal_requires_trusted_peer_origin_and_token_and_is_not_cached(self):
        fake_key = "test-key-for-local-reveal"
        path = server.credential_path(self.root)
        server.credentials.save(path, fake_key)
        with patch.object(server.credentials, "key", fake_key):
            response = self.client.post("/api/key/reveal", json={})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["key"], fake_key)
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertNotIn(fake_key, str(self.client.get("/api/bootstrap").json()))
            with TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 1234)) as local:
                self.assertEqual(local.post("/api/key/reveal", json={}).status_code, 403)
                self.assertEqual(local.get("/api/key/reveal").status_code, 405)
            with (
                patch.object(server, "lan_addresses", return_value=["192.168.1.10"]),
                TestClient(
                    server.app, base_url="http://192.168.1.10:8766", client=("192.168.1.20", 1234),
                    headers={"origin": "http://192.168.1.10:8766", "x-dweather-session": server.session_token},
                ) as lan,
            ):
                allowed = lan.post("/api/key/reveal", json={})
                self.assertEqual(allowed.status_code, 200)
                self.assertEqual(allowed.json()["key"], fake_key)
                self.assertIn("no-store", allowed.headers["cache-control"])
                self.assertEqual(
                    lan.post("/api/key/reveal", json={}, headers={"origin": "http://evil.example"}).status_code, 403
                )
                self.assertEqual(
                    lan.post("/api/key/reveal", json={}, headers={"x-dweather-session": "invalid"}).status_code, 403
                )
            with (
                patch.object(server, "lan_addresses", return_value=["192.168.1.10"]),
                TestClient(
                    server.app, base_url="http://192.168.1.10:8766", client=("8.8.8.8", 1234),
                    headers={"origin": "http://192.168.1.10:8766", "x-dweather-session": server.session_token},
                ) as public,
            ):
                self.assertEqual(public.post("/api/key/reveal", json={}).status_code, 403)
        with patch.object(server.credentials, "key", ""):
            missing = self.client.post("/api/key/reveal", json={})
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json()["code"], "E_KEY_MISSING")
            self.assertIn("no-store", missing.headers["cache-control"])

    def test_writes_require_origin_and_session_token(self):
        with TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 12345)) as untrusted:
            token = untrusted.get("/api/bootstrap").json()["token"]
            self.assertEqual(untrusted.post("/api/settings", json={"units": "metric"}).status_code, 403)
            self.assertEqual(
                untrusted.post(
                    "/api/settings", json={"units": "metric"}, headers={"origin": "http://localhost"}
                ).status_code,
                403,
            )
            self.assertEqual(
                untrusted.post(
                    "/api/settings", json={"units": "metric"}, headers={"x-dweather-session": token}
                ).status_code,
                403,
            )
            self.assertEqual(
                untrusted.post(
                    "/api/settings",
                    json={"units": "metric"},
                    headers={"origin": "http://localhost", "x-dweather-session": token},
                ).status_code,
                200,
            )

    def test_weather_get_never_fetches_provider(self):
        city = City("Seattle", 47.6, -122.3)
        with patch.object(server, "guess_city", return_value=city):
            self.client.post("/api/location", json={})
        with patch.object(server, "cached_timeline", side_effect=AssertionError("network")):
            self.assertEqual(self.client.get(f"/api/weather/{city.id}?force=true").status_code, 404)
            server.cache.put(f"timeline:imperial:{city.id}", {"latitude": 47.6, "longitude": -122.3})
            self.assertEqual(self.client.get(f"/api/weather/{city.id}").status_code, 200)

    def test_clock_preference_defaults_validates_and_persists(self):
        self.assertEqual(self.client.get("/api/config").json()["clock_format"], "system")
        self.assertEqual(self.client.post("/api/settings", json={"clock_format": "24h"}).status_code, 200)
        self.assertEqual(self.client.get("/api/config").json()["clock_format"], "24h")
        self.assertEqual(self.client.post("/api/settings", json={"clock_format": "invalid"}).status_code, 400)
        self.assertEqual(self.client.get("/api/config").json()["clock_format"], "24h")

    def test_config_get_never_repairs_corrupt_file(self):
        path = self.root / "config.json"
        path.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.client.get("/api/config").status_code, 200)
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
        self.assertFalse(path.with_name("config.json.bad").exists())
        notice = self.client.get("/api/config").json()["config_notice"]
        self.assertIn("E_CONFIG_CORRUPT", notice)
        self.assertIn(str(path.resolve()), notice)

    def test_newer_config_is_reported_without_overwrite(self):
        path = self.root / "config.json"
        original = '{"version":2,"theme":"dark"}'
        path.write_text(original, encoding="utf-8")
        response = self.client.get("/api/bootstrap")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "E_CONFIG_NEWER")
        self.assertTrue(response.json()["action"])
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_dismissals_are_persistent_across_clients_and_restorable(self):
        self.assertEqual(
            self.client.post(
                "/api/dismissals", json={"action": "dismiss", "kind": "alert", "city": "city", "key": "warning-1"}
            ).status_code,
            200,
        )
        with TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 12345)) as another:
            self.assertEqual(another.get("/api/bootstrap").json()["dismissals"]["alerts"]["city"], ["warning-1"])
        restored = self.client.post(
            "/api/dismissals", json={"action": "restore", "kind": "alert", "city": "city"}
        ).json()
        self.assertNotIn("city", restored["alerts"])
        notice = self.client.post(
            "/api/dismissals", json={"action": "dismiss", "kind": "notice", "key": "cached-city"}
        ).json()
        self.assertIn("cached-city", notice["notices"])
        restored = self.client.post(
            "/api/dismissals", json={"action": "restore", "kind": "notice", "key": "cached-city"}
        ).json()
        self.assertNotIn("cached-city", restored["notices"])

    def test_control_requires_secret_and_stops_only_own_server(self):
        fake_server = Mock()
        fake_server.should_exit = False
        with patch.object(server, "control_token", "secret-token"), patch.object(server, "running_server", fake_server):
            self.assertEqual(self.client.post("/api/control/stop").status_code, 403)
            self.assertFalse(fake_server.should_exit)
            headers = {"x-dweather-control": "secret-token"}
            self.assertEqual(self.client.get("/api/control/status", headers=headers).json()["service"], "dWeather")
            self.assertEqual(self.client.post("/api/control/stop", headers=headers).status_code, 200)
            self.assertTrue(fake_server.should_exit)

    def test_control_cleanup_only_removes_matching_token(self):
        path = self.root / "control.json"
        path.write_text('{"token":"another-instance"}', encoding="utf-8")
        server.remove_control_file(path, "old-token")
        self.assertTrue(path.exists())
        server.remove_control_file(path, "another-instance")
        self.assertFalse(path.exists())

    def test_location_saves_name_and_stable_ids(self):
        city = City("Springfield, Illinois", 39.78, -89.65)
        with patch.object(server, "guess_city", return_value=city):
            self.assertEqual(self.client.post("/api/location", json={}).json()["name"], city.name)
        result = self.client.get("/api/config").json()
        self.assertEqual(result["home_city"], city.id)
        with patch.object(server, "resolve_city", return_value=City("Springfield, Illinois", 1, 2)):
            self.client.post("/api/cities", json={"query": "another"})
        self.assertEqual(self.client.delete("/api/cities/1.000000,2.000000").status_code, 200)
        self.assertEqual(self.client.get("/api/config").json()["home_city"], city.id)

    def test_startup_uses_only_override_key_and_ignores_inherited_key(self):
        project = self.root / "project"
        override = self.root / "override"
        checkout_file = project / "config" / "secrets" / ".env"
        checkout_file.parent.mkdir(parents=True)
        checkout_file.write_text("VISUAL_CROSSING_API_KEY=synthetic-checkout\n", encoding="utf-8")
        with (
            patch("dweather.paths.PROJECT_ROOT", project),
            patch.object(server, "ROOT", override),
            patch.object(server, "CONFIG_PATH", override / "config.json"),
            patch.object(server, "Worker"),
            patch.dict(os.environ, {
                "DWEATHER_DATA_DIR": str(override), "VISUAL_CROSSING_API_KEY": "synthetic-inherited",
            }),
        ):
            with self.assertLogs("dweather", "WARNING") as log, self.client:
                self.assertFalse(self.client.get("/api/config").json()["api_key_set"])
                self.assertEqual(os.environ["VISUAL_CROSSING_API_KEY"], "synthetic-inherited")
            self.assertIn(str(server.credential_path(override)), "\n".join(log.output))
            self.assertNotIn("synthetic-inherited", "\n".join(log.output))
            (override / ".env").write_text("VISUAL_CROSSING_API_KEY=synthetic-local\n", encoding="utf-8")
            with self.client:
                self.assertTrue(self.client.get("/api/config").json()["api_key_set"])
                self.assertEqual(server.credentials.key, "synthetic-local")
                self.assertEqual(os.environ["VISUAL_CROSSING_API_KEY"], "synthetic-inherited")
        self.assertIn("synthetic-checkout", checkout_file.read_text(encoding="utf-8"))

    def test_key_entry_preserves_env_and_never_returns_key(self):
        env_file = server.credential_path(self.root)
        env_file.parent.mkdir()
        env_file.write_text("# keep this\nOTHER=value\nVISUAL_CROSSING_API_KEY=old\n", encoding="utf-8")
        server.cache.failures["x"] = (1000, "HTTP 401")
        worker = Mock()
        key = "test-quote-'\\-secret"
        with patch.dict(os.environ, {"VISUAL_CROSSING_API_KEY": "synthetic-inherited"}), (
            patch.object(server, "background_worker", worker)
        ):
            result = self.client.post("/api/key", json={"key": key})
            self.assertEqual(result.status_code, 200)
            self.assertNotIn(key, result.text)
            self.assertNotIn(key, self.client.get("/api/config").text)
            self.assertEqual(os.environ["VISUAL_CROSSING_API_KEY"], "synthetic-inherited")
            self.assertEqual(server.credentials.key, key)
        self.assertEqual(dotenv_values(env_file)["VISUAL_CROSSING_API_KEY"], key)
        self.assertIn("# keep this\nOTHER=value\n", env_file.read_text())
        self.assertEqual(server.cache.failures, {})
        worker.wake.assert_called_once()

    def test_key_entry_rejects_newline_without_write(self):
        for key in ("", " \t ", "secret\nEVIL=1", "secret\rvalue", "KEY123\n", "bad key", "smart’quote"):
            response = self.client.post("/api/key", json={"key": key})
            self.assertEqual(response.status_code, 400)
            if key:
                self.assertNotIn(key, response.text)
        self.assertFalse(server.credential_path(self.root).exists())

    def test_key_entry_trims_surrounding_spaces(self):
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.post("/api/key", json={"key": "  KEY123  "})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("VISUAL_CROSSING_API_KEY", os.environ)
            self.assertEqual(dotenv_values(server.credential_path(self.root))["VISUAL_CROSSING_API_KEY"], "KEY123")

    def test_key_save_does_not_overwrite_concurrent_file_edit(self):
        path = server.credential_path(self.root)
        server.credentials.save(path, "synthetic-current")

        def edit_while_staging(staged, name, key, **kwargs):
            path.write_text("VISUAL_CROSSING_API_KEY=synthetic-edit\n", encoding="utf-8")
            return write_dotenv_key(staged, name, key, **kwargs)

        with patch("dweather.config.set_key", side_effect=edit_while_staging):
            response = self.client.post("/api/key", json={"key": "synthetic-pending"})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("synthetic-", response.text)
        self.assertEqual(server.credentials.key, "synthetic-current")
        self.assertEqual(dotenv_values(path)["VISUAL_CROSSING_API_KEY"], "synthetic-edit")
        self.assertFalse(list(path.parent.glob(".credentials-*")))

    def test_key_verification_distinguishes_missing_rejected_and_unavailable(self):
        server.key_validation.clear()
        with patch.object(server.credentials, "key", ""):
            self.assertEqual(self.client.post("/api/key/verify", json={}).json()["status"], "missing")
            server.credentials.key = "private-test-key"
            self.assertEqual(self.client.get("/api/config").json()["api_key_status"], "unverified")
            with patch.object(server, "timeline", return_value={}) as check:
                response = self.client.post("/api/key/verify", json={})
            self.assertEqual(response.json()["status"], "valid")
            self.assertNotIn("private-test-key", response.text)
            self.assertEqual(self.client.get("/api/config").json()["api_key_status"], "valid")
            check.assert_called_once_with("0,0", api_key="private-test-key", resolve_only=True)
            with patch.object(server, "timeline", side_effect=AssertionError("duplicate request")):
                self.assertEqual(self.client.post("/api/key/verify", json={}).json()["status"], "valid")
            with patch.object(server.time, "monotonic", return_value=server.time.monotonic() + 901):
                self.assertEqual(self.client.get("/api/config").json()["api_key_status"], "unverified")
            server.key_validation.clear()
            with patch.object(server, "timeline", side_effect=RuntimeError("Weather service returned HTTP 401")):
                self.assertEqual(self.client.post("/api/key/verify", json={}).json()["status"], "rejected")
            server.key_validation.clear()
            with patch.object(server, "timeline", side_effect=RuntimeError("Weather service is unavailable")):
                self.assertEqual(self.client.post("/api/key/verify", json={}).json()["status"], "unverified")
            server.credentials.key = "different-key"
            self.assertEqual(self.client.get("/api/config").json()["api_key_status"], "unverified")
            def replace_key(*_args, **_kwargs):
                server.credentials.key = "newer-key"
                return {}

            with patch.object(server, "timeline", side_effect=replace_key):
                self.assertEqual(self.client.post("/api/key/verify", json={}).json()["status"], "unverified")
        server.key_validation.clear()

    def test_invalid_query_and_unexpected_response(self):
        self.assertEqual(self.client.post("/api/cities", json={"query": " "}).status_code, 400)
        self.assertEqual(self.client.post("/api/cities", json={"query": "x" * 201}).status_code, 400)
        with patch.object(server, "resolve_city", side_effect=KeyError("latitude")):
            result = self.client.post("/api/cities", json={"query": "Seattle"})
        self.assertEqual(result.json()["code"], "E_PROVIDER")
        self.assertTrue(result.json()["action"])

    def test_duplicate_city_stale_weather_and_home_reassignment(self):
        first = City("Seattle", 47.6, -122.3)
        with patch.object(server, "guess_city", return_value=first):
            self.client.post("/api/location", json={})
        with patch.object(server, "resolve_city", return_value=City("Seattle, United States", 47.62, -122.32)):
            self.client.post("/api/cities", json={"query": "Seattle"})
        self.assertEqual(len(self.client.get("/api/config").json()["cities"]), 1)
        second = City("Tacoma", 47.25, -122.44)
        with patch.object(server, "resolve_city", return_value=second):
            self.client.post("/api/cities", json={"query": "Tacoma"})
        with patch.object(server, "cached_timeline") as fetch:
            fetch.return_value.data = {"latitude": 47.6, "longitude": -122.3}
            fetch.return_value.updated_at = 100
            fetch.return_value.stale = True
            fetch.return_value.error = "Offline"
            result = self.client.post(f"/api/weather/{first.id}/refresh", json={}).json()
        self.assertTrue(result["stale"])
        self.assertIn("E_PROVIDER", result["error"])
        self.client.delete(f"/api/cities/{first.id}")
        self.assertEqual(self.client.get("/api/config").json()["home_city"], second.id)

    def test_location_invalid_response_and_clear_backoff(self):
        with patch.object(server, "guess_city", side_effect=TypeError("bad JSON")):
            self.assertIsNone(self.client.post("/api/location", json={}).json())
        server.cache.failures["x"] = (1000, "failed")
        self.client.post("/api/cache/clear", json={})
        self.assertEqual(server.cache.failures, {})

    def test_tile_payload_and_startup_setting(self):
        city = City("Seattle", 47.6, -122.3)
        with patch.object(server, "guess_city", return_value=city):
            self.client.post("/api/location", json={})
        weather = {
            "latitude": 47.6,
            "longitude": -122.3,
            "currentConditions": {"conditions": "Rain", "icon": "rain", "temp": 50, "feelslike": 46, "humidity": 72,
                                  "uvindex": 3, "winddir": 270, "windspeed": 11},
            "days": [{"datetime": "2026-11-19", "icon": "rain", "tempmax": 55, "tempmin": 44, "precipprob": 70}],
            "alerts": [{"event": "Wind Advisory"}],
        }
        with patch.object(server, "cached_timeline", side_effect=AssertionError("network")):
            self.assertEqual(self.client.get("/api/tile").status_code, 404)
            server.cache.put(f"timeline:imperial:{city.id}", weather, now=1)
            result = self.client.get("/api/tile").json()
        self.assertEqual(result["days"][0]["weekday"], "Th")
        self.assertEqual(result["days"][0]["precip"], 70)
        self.assertEqual(result["current"]["temp"], 50)
        self.assertEqual(result["current"]["feels_like"], 46)
        self.assertEqual(result["current"]["humidity"], 72)
        self.assertEqual(result["current"]["uv_index"], 3)
        self.assertEqual(result["advisory"]["count"], 1)
        self.assertEqual(result["advisory"]["event"], "Wind Advisory")
        self.assertTrue(result["stale"])
        self.assertNotIn("key", result)
        self.assertEqual(self.client.get("/api/tile/rendered").status_code, 404)
        server.cache.put(f"timeline:metric:{city.id}", weather)
        self.client.post("/api/settings", json={"units": "metric"})
        with patch.object(server, "cached_timeline", side_effect=AssertionError("network")):
            fresh = self.client.get("/api/tile").json()
        self.assertEqual(fresh["units"], "metric")
        self.assertFalse(fresh["stale"])
        with patch.object(server, "cached_timeline", side_effect=AssertionError("network")):
            rendered = self.client.get("/api/tile/rendered")
        self.assertEqual(rendered.status_code, 200)
        self.assertEqual(rendered.headers["cache-control"], "no-store")
        self.assertEqual(rendered.json()["type"], "update")
        self.assertIn("TileWide", rendered.json()["xml"])
        self.assertIn('placement="background"', rendered.json()["xml"])
        self.assertIn("⚠ Seattle", rendered.json()["xml"])
        self.assertEqual(self.client.post("/api/settings", json={"tile_backdrop": "yes"}).status_code, 400)
        response = self.client.post("/api/settings", json={"tile_backdrop": False, "tile_alerts": False})
        self.assertEqual(response.status_code, 200)
        plain = self.client.get("/api/tile/rendered").json()["xml"]
        self.assertNotIn('placement="background"', plain)
        self.assertNotIn("⚠ Seattle", plain)
        self.assertFalse(rendered.json()["background_refresh"])
        self.client.post("/api/settings", json={"background_refresh": True})
        self.assertTrue(self.client.get("/api/tile/rendered").json()["background_refresh"])
        with patch.object(server, "set_startup") as startup:
            self.assertEqual(self.client.post("/api/settings", json={"start_on_login": True}).status_code, 200)
            startup.assert_called_once_with(True, server.PROJECT_ROOT)
        self.assertTrue(self.client.get("/api/config").json()["start_on_login"])

    def test_primary_tile_delivery_uses_cached_home_and_throttles(self):
        from dweather.config import Config, save_config

        city = City("Seattle", 47.6, -122.3)
        save_config(self.root / "config.json", Config(cities=[city], home_city=city.id))
        with (patch.object(server, "primary_tile_key", None), patch.object(server, "primary_tile_last", 0),
              patch.object(server, "launch_tile_action", return_value=True) as launch):
            server.publish_primary_tile()
            launch.assert_not_called()
            server.cache.put(f"timeline:imperial:{city.id}", {"test": "cached"})
            server.publish_primary_tile()
            server.publish_primary_tile()
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0], "primary")
            self.client.post("/api/settings", json={"tile_backdrop": False})
            server.publish_primary_tile()
            self.assertEqual(launch.call_count, 2)

    def test_home_refresh_wakes_worker_without_running_tile_helper_in_request(self):
        city = City("Seattle", 47.6, -122.3)
        with patch.object(server, "resolve_city", return_value=city):
            self.client.post("/api/cities", json={"query": "Seattle"})
        payload = {"resolvedAddress": "Seattle", "latitude": 47.6, "longitude": -122.3,
                   "days": [{"datetime": "2026-11-19", "tempmax": 55, "tempmin": 44}],
                   "currentConditions": {"temp": 50}, "alerts": []}
        with (patch.object(server, "cached_timeline") as fetch, patch.object(server, "background_worker") as worker,
              patch.object(server, "publish_primary_tile") as publish):
            fetch.return_value.data = payload
            fetch.return_value.updated_at = 100
            fetch.return_value.stale = False
            fetch.return_value.error = None
            response = self.client.post(f"/api/weather/{city.id}/refresh", json={})
            self.assertEqual(response.status_code, 200)
            worker.wake.assert_called_once()
            publish.assert_not_called()

    def test_primary_tile_waits_until_server_is_ready(self):
        from dweather.config import Config, save_config

        city = City("Seattle", 47.6, -122.3)
        save_config(self.root / "config.json", Config(cities=[city], home_city=city.id))
        server.cache.put(f"timeline:imperial:{city.id}", {"test": "cached"})
        instance = Mock(started=False)
        instance.config.port = 8766
        with (patch.object(server, "running_server", instance), patch.object(server, "primary_tile_key", None),
              patch.object(server, "primary_tile_last", 0),
              patch.object(server, "launch_tile_action", return_value=True) as launch):
            server.publish_primary_tile()
            launch.assert_not_called()
            instance.started = True
            server.publish_primary_tile()
            launch.assert_called_once_with("primary", 8766)

    def test_primary_tile_retries_after_failed_delivery(self):
        from dweather.config import Config, save_config

        city = City("Seattle", 47.6, -122.3)
        save_config(self.root / "config.json", Config(cities=[city], home_city=city.id))
        server.cache.put(f"timeline:imperial:{city.id}", {"test": "cached"})
        with (patch.object(server, "primary_tile_key", None), patch.object(server, "primary_tile_last", 0),
              patch.object(server, "launch_tile_action", side_effect=[False, True]) as launch):
            server.publish_primary_tile()
            server.publish_primary_tile()
            self.assertEqual(launch.call_count, 2)

    def test_rendered_tile_rejects_lan_clients(self):
        with TestClient(server.app, base_url="http://localhost", client=("192.168.1.5", 12345)) as client:
            self.assertEqual(client.get("/api/tile/rendered").status_code, 403)

    def test_web_tile_preview_and_pin_routes_are_removed(self):
        self.assertEqual(self.client.get("/api/tile/preview").status_code, 404)
        self.assertEqual(self.client.get("/api/tile/status").status_code, 404)
        self.assertEqual(self.client.get("/api/tile/asset/weather/rain").status_code, 404)
        self.assertEqual(self.client.post("/api/tile/action", json={"action": "pin"}).status_code, 404)
        self.assertEqual(self.client.post("/api/tile/enable", json={"enabled": True}).status_code, 404)
        self.assertNotIn("tile_session", self.client.get("/api/background-status").json())


if __name__ == "__main__":
    unittest.main()
