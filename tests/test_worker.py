import json
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dweather.cache import Cache, CacheEntry
from dweather.config import Config, save_config
from dweather.models import Alert, City
from dweather.notifications import notify_new
from dweather.worker import Worker, background_refresh_code, failure_delay, refresh_once


class WorkerTests(unittest.TestCase):
    def test_background_failure_classification_is_safe_and_specific(self):
        cases = {
            "Weather service returned HTTP 401": "E_BACKGROUND_AUTH",
            "Weather service returned HTTP 403": "E_BACKGROUND_AUTH",
            "Weather service returned HTTP 429": "E_BACKGROUND_RATE_LIMIT",
            "Weather service returned HTTP 503": "E_BACKGROUND_PROVIDER",
            "Weather service is unavailable": "E_BACKGROUND_UNREACHABLE",
            "VISUAL_CROSSING_API_KEY is not set": "E_BACKGROUND_KEY_MISSING",
            "unexpected secret=abc123": "E_BACKGROUND_STALE",
            None: "E_BACKGROUND_STALE",
        }
        for reason, expected in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(background_refresh_code(reason), expected)

    def test_worker_propagates_cached_refresh_failure(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            city = City("Seattle", 47.6, -122.3)
            save_config(root / "config.json", Config(cities=[city], home_city=city.id, background_refresh=True))
            cache = Cache(root / "cache")
            worker = Worker(root, cache, mutex_name=f"Local\\dWeatherTest-{uuid.uuid4()}")
            worker.on_cycle = worker.stop_event.set
            worker.wake_event.set()
            with patch("dweather.worker.cached_timeline", return_value=CacheEntry(
                {}, 0, True, "Weather service returned HTTP 429"
            )):
                worker._run()
            self.assertEqual(worker.error_code, "E_BACKGROUND_RATE_LIMIT")

    def test_retry_delay(self):
        self.assertEqual(failure_delay(1), 120)
        self.assertEqual(failure_delay(2), 600)

    def test_dedup_persists_and_failures_are_not_marked(self):
        with TemporaryDirectory() as directory:
            city = City("Seattle", 47.6, -122.3)
            alert = Alert("Flood", "Flood warning", onset="2026-11-19")
            path = Path(directory) / "alerts.json"
            with self.assertRaises(RuntimeError):
                notify_new(city, [alert], path, send=lambda *_: (_ for _ in ()).throw(RuntimeError()))
            sent = []
            self.assertEqual(notify_new(city, [alert], path, send=lambda *a: sent.append(a)), 1)
            self.assertEqual(notify_new(city, [alert], path, send=lambda *a: sent.append(a)), 0)
            self.assertEqual(
                notify_new(
                    city, [Alert("Flood", "Updated text", onset="2026-11-19")], path, send=lambda *a: sent.append(a)
                ),
                0,
            )
            self.assertEqual(len(sent), 1)

    def test_legacy_alert_state_is_backed_up_and_newer_state_is_preserved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "alerts.json"
            original = '["old-alert"]'
            path.write_text(original, encoding="utf-8")
            city = City("Seattle", 47.6, -122.3)
            notify_new(city, [Alert("Wind")], path, send=lambda *_: None)
            self.assertEqual(path.with_name("alerts.json.premigration").read_text(encoding="utf-8"), original)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 1)
            newer = '{"version":2,"sent":[]}'
            path.write_text(newer, encoding="utf-8")
            with self.assertRaises(ValueError):
                notify_new(city, [Alert("Rain")], path, send=lambda *_: None)
            self.assertEqual(path.read_text(encoding="utf-8"), newer)

    def test_worker_respects_toggles_and_ignores_stale_alerts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            city = City("Seattle", 47.6, -122.3)
            config = Config(cities=[city], home_city=city.id)
            save_config(root / "config.json", config)
            cache = Cache(root / "cache")
            with patch("dweather.worker.cached_timeline") as fetch:
                refresh_once(root, cache)
                fetch.assert_not_called()
                config.warning_notifications = True
                save_config(root / "config.json", config)
                fetch.return_value = CacheEntry({}, 0, True, "offline")
                with patch("dweather.worker.notify_new") as notify:
                    refresh_once(root, cache)
                    notify.assert_not_called()
                fetch.assert_called_once()

    def test_worker_filters_ignored_alerts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            city = City("Seattle", 47.6, -122.3)
            config = Config(
                cities=[city], home_city=city.id, warning_notifications=True, ignore_warning_words=["flood"]
            )
            save_config(root / "config.json", config)
            data = {
                "latitude": 47.6,
                "longitude": -122.3,
                "alerts": [{"event": "Flood warning"}, {"event": "Wind warning"}],
            }
            with (
                patch("dweather.worker.cached_timeline", return_value=CacheEntry(data, 1, False)),
                patch("dweather.worker.notify_new") as notify,
            ):
                refresh_once(root, Cache(root / "cache"))
            self.assertEqual([a.event for a in notify.call_args.args[1]], ["Wind warning"])

    def test_burst_cap_and_corrupt_state_backup(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "alerts.json"
            path.write_text("not-json", encoding="utf-8")
            city = City("Seattle", 47.6, -122.3)
            alerts = [Alert(f"Alert {i}") for i in range(5)]
            sent = []
            self.assertEqual(notify_new(city, alerts, path, send=lambda *a: sent.append(a)), 3)
            self.assertTrue(path.with_name("alerts.json.bad").exists())
            self.assertEqual(notify_new(city, alerts, path, send=lambda *a: sent.append(a)), 2)
            self.assertEqual(len(sent), 5)
