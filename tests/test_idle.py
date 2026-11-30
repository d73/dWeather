import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from dweather import server
from dweather.config import Config, save_config


class IdleTests(unittest.IsolatedAsyncioTestCase):
    async def test_unchanged_idle_ticks_do_not_reopen_config(self):
        process = SimpleNamespace(should_exit=False)
        tracker = server.RequestActivity()
        ticks = 0

        async def tick(_interval):
            nonlocal ticks
            ticks += 1
            process.should_exit = ticks >= 3

        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            save_config(path, Config())
            self.assertEqual(server.idle_timeout_seconds(path), 3600)
            with (
                patch.object(server, "CONFIG_PATH", path),
                patch.object(server.asyncio, "sleep", side_effect=tick),
                patch.object(Path, "open", autospec=True, side_effect=Path.open) as opener,
            ):
                await server.stop_when_idle(process, tracker)
            self.assertEqual(ticks, 3)
            opener.assert_not_called()

    async def test_shutdown_waits_for_activity_and_active_requests(self):
        tracker = server.RequestActivity()
        process = SimpleNamespace(should_exit=False)
        with (
            patch.object(server, "idle_timeout_seconds", return_value=0.15),
            patch.object(server, "IDLE_POLL_SECONDS", 0.01),
            patch.object(server, "background_features_enabled", return_value=False),
        ):
            task = asyncio.create_task(server.stop_when_idle(process, tracker))
            try:
                await asyncio.sleep(0.09)
                tracker.begin()
                await asyncio.sleep(0.2)
                self.assertFalse(process.should_exit)
                tracker.end()
                await asyncio.sleep(0.09)
                self.assertFalse(process.should_exit)
                await asyncio.wait_for(task, 0.2)
                self.assertTrue(process.should_exit)
            finally:
                task.cancel()

    async def test_enabled_unknown_and_toggled_background_settings(self):
        tracker = server.RequestActivity()
        process = SimpleNamespace(should_exit=False)
        setting = [True]
        with (
            patch.object(server, "idle_timeout_seconds", return_value=0.05),
            patch.object(server, "IDLE_POLL_SECONDS", 0.01),
            patch.object(server, "background_features_enabled", side_effect=lambda _: setting[0]),
        ):
            task = asyncio.create_task(server.stop_when_idle(process, tracker))
            try:
                await asyncio.sleep(0.12)
                self.assertFalse(process.should_exit)
                setting[0] = None
                await asyncio.sleep(0.08)
                self.assertFalse(process.should_exit)
                setting[0] = False
                await asyncio.wait_for(task, 0.2)
                self.assertTrue(process.should_exit)
            finally:
                task.cancel()

    async def test_enabling_background_before_timeout_prevents_shutdown(self):
        tracker = server.RequestActivity()
        process = SimpleNamespace(should_exit=False)
        setting = [False]
        with (
            patch.object(server, "idle_timeout_seconds", return_value=0.1),
            patch.object(server, "IDLE_POLL_SECONDS", 0.01),
            patch.object(server, "background_features_enabled", side_effect=lambda _: setting[0]),
        ):
            task = asyncio.create_task(server.stop_when_idle(process, tracker))
            try:
                await asyncio.sleep(0.04)
                setting[0] = True
                await asyncio.sleep(0.14)
                self.assertFalse(process.should_exit)
            finally:
                task.cancel()

    async def test_changing_idle_timeout_applies_without_restart(self):
        tracker = server.RequestActivity()
        process = SimpleNamespace(should_exit=False)
        timeout = [0]
        with (
            patch.object(server, "idle_timeout_seconds", side_effect=lambda _: timeout[0]),
            patch.object(server, "IDLE_POLL_SECONDS", 0.01),
            patch.object(server, "background_features_enabled", return_value=False),
        ):
            task = asyncio.create_task(server.stop_when_idle(process, tracker))
            try:
                await asyncio.sleep(0.08)
                self.assertFalse(process.should_exit)
                timeout[0] = 0.05
                await asyncio.wait_for(task, 0.2)
                self.assertTrue(process.should_exit)
            finally:
                task.cancel()

    def test_background_settings_are_read_without_repair(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            self.assertFalse(server.background_features_enabled(path))
            for key in ("background_refresh", "warning_notifications"):
                path.write_text(json.dumps({key: True}), encoding="utf-8")
                self.assertTrue(server.background_features_enabled(path))
            path.write_text("not json", encoding="utf-8")
            self.assertIsNone(server.background_features_enabled(path))
            self.assertEqual(path.read_text(encoding="utf-8"), "not json")
            path.write_text('{"background_refresh": "yes"}', encoding="utf-8")
            self.assertIsNone(server.background_features_enabled(path))

    def test_idle_setting_supports_never_and_validated_minutes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            self.assertEqual(server.idle_timeout_seconds(path), 3600)
            for minutes, seconds in ((0, 0), (5, 300), (60, 3600)):
                path.write_text(json.dumps({"idle_shutdown_minutes": minutes}), encoding="utf-8")
                self.assertEqual(server.idle_timeout_seconds(path), seconds)
            path.write_text('{"idle_shutdown_minutes": 1}', encoding="utf-8")
            self.assertIsNone(server.idle_timeout_seconds(path))

    async def test_middleware_tracks_complete_request_even_on_error(self):
        tracker = server.RequestActivity()

        async def app(scope, receive, send):
            self.assertEqual(tracker.active, 1)
            raise RuntimeError("disconnected")

        with patch.object(server, "activity", tracker):
            middleware = server.ActivityMiddleware(app)
            with self.assertRaisesRegex(RuntimeError, "disconnected"):
                await middleware({"type": "http"}, None, None)
        self.assertEqual(tracker.active, 0)

    async def test_control_and_health_checks_do_not_extend_idle(self):
        tracker = server.RequestActivity()
        before = tracker.last_activity

        async def app(scope, receive, send):
            self.assertEqual(tracker.active, 0)

        with patch.object(server, "activity", tracker):
            for path in ("/api/control/status", "/api/health", "/api/background-status", "/api/tile/rendered"):
                await server.ActivityMiddleware(app)({"type": "http", "path": path}, None, None)
        self.assertEqual(tracker.last_activity, before)


if __name__ == "__main__":
    unittest.main()
