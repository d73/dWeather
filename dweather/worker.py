"""One worker per server process; uses the same cached requests as the UI."""

import logging
import os
import re
import threading
from pathlib import Path

from dweather.cache import Cache
from dweather.config import load_config
from dweather.notifications import notify_new
from dweather.paths import config_root
from dweather.visual_crossing import cached_timeline, filter_alerts, normalize

log = logging.getLogger(__name__)
MUTEX_RETRY_SECONDS = 5
WORKER_MUTEX = r"Local\dWeatherBackgroundWorker"
BACKGROUND_REFRESH_CODES = frozenset({
    "E_BACKGROUND_STALE", "E_BACKGROUND_AUTH", "E_BACKGROUND_KEY_MISSING", "E_BACKGROUND_RATE_LIMIT",
    "E_BACKGROUND_UNREACHABLE", "E_BACKGROUND_PROVIDER",
})


def background_refresh_code(reason: str | None) -> str:
    """Classify known provider failures without exposing the raw exception."""
    if not isinstance(reason, str):
        return "E_BACKGROUND_STALE"
    if reason == "VISUAL_CROSSING_API_KEY is not set":
        return "E_BACKGROUND_KEY_MISSING"
    if reason in {"Weather service is unavailable", "timed out"}:
        return "E_BACKGROUND_UNREACHABLE"
    match = re.fullmatch(r"Weather service returned HTTP (\d{3})", reason)
    if match:
        status = int(match.group(1))
        if status in (401, 403):
            return "E_BACKGROUND_AUTH"
        if status == 429:
            return "E_BACKGROUND_RATE_LIMIT"
        if 500 <= status <= 599:
            return "E_BACKGROUND_PROVIDER"
    return "E_BACKGROUND_STALE"


def failure_delay(consecutive_failures: int) -> int:
    return 120 if consecutive_failures <= 1 else 600


def refresh_once(root: Path, cache: Cache, api_key: str = "") -> str | None:
    config = load_config(config_root(root) / "config.json")
    if not (config.background_refresh or config.warning_notifications):
        return None
    city = next((c for c in config.cities if c.id == config.home_city), None)
    if city is None:
        return None
    result = cached_timeline(city, config.units, cache, api_key=api_key, ttl_seconds=config.weather_ttl_seconds)
    if result.stale:
        return background_refresh_code(result.error)
    # A stale forecast must not generate new warnings.
    if config.warning_notifications and not result.stale:
        alerts = filter_alerts(normalize(result.data).alerts, config.ignore_warning_words)
        notify_new(city, alerts, root / "alert-state.json")
    return None


class Worker:
    def __init__(self, root: Path, cache: Cache, on_cycle=None, *, mutex_name: str = WORKER_MUTEX, credential_key=None):
        self.root, self.cache = root, cache
        self.on_cycle = on_cycle
        self.mutex_name = mutex_name
        self.credential_key = credential_key
        self.error: str | None = None
        self.error_code: str | None = None
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="dweather-refresh", daemon=True)

    def _run(self):
        mutex = kernel = None
        try:
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
                kernel.CreateMutexW.restype = wintypes.HANDLE
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                while not self.stop_event.is_set():
                    ctypes.set_last_error(0)
                    mutex = kernel.CreateMutexW(None, False, self.mutex_name)
                    error = ctypes.get_last_error()
                    if not mutex:
                        raise OSError("Could not create background worker mutex")
                    if error != 183:
                        self.error = self.error_code = None
                        break
                    kernel.CloseHandle(mutex)
                    mutex = None
                    if self.error_code != "E_BACKGROUND_BUSY":
                        log.warning("Another dWeather background worker is already running")
                    self.error = "Another background worker is already running."
                    self.error_code = "E_BACKGROUND_BUSY"
                    if self.stop_event.wait(MUTEX_RETRY_SECONDS):
                        return
            failures = 0
            while not self.stop_event.is_set():
                delay = 30
                try:
                    key = self.credential_key() if self.credential_key is not None else ""
                    issue = refresh_once(self.root, self.cache, key)
                    self.error = issue
                    if self.on_cycle:
                        self.on_cycle()
                    self.error_code = (issue if isinstance(issue, str) and issue in BACKGROUND_REFRESH_CODES
                                       else "E_BACKGROUND_STALE" if issue else None)
                    failures = 0
                except Exception:  # noqa: BLE001 - keep the worker alive after provider/toast failures
                    self.error = (
                        "Background update failed. Check the connection, API key and Windows notification settings."
                    )
                    self.error_code = "E_BACKGROUND"
                    failures += 1
                    delay = failure_delay(failures)
                    log.exception("Background weather refresh or notification failed; retrying in %s seconds", delay)
                self.wake_event.wait(delay)
                self.wake_event.clear()
        except Exception:
            self.error = "Background worker could not start. Restart dWeather and check for another instance."
            self.error_code = "E_BACKGROUND_START"
            log.exception("Background worker could not start")
        finally:
            if mutex and kernel is not None:
                kernel.CloseHandle(mutex)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()
        self.thread.join(timeout=20)

    def wake(self):
        self.wake_event.set()
