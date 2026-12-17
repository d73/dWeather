"""Trusted LAN HTTP API; blocking provider calls run in FastAPI's thread pool."""

import asyncio
import contextlib
import hashlib
import hmac
import importlib.util
import ipaddress
import json
import logging
import os
import secrets
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dweather.cache import Cache, CacheEntry
from dweather.city_labels import medium_name, saved_names
from dweather.config import (
    Config,
    ConfigSnapshot,
    FutureConfigVersion,
    ProviderCredentials,
    load_config,
    read_config_snapshot,
    save_config,
)
from dweather.dismissals import read_dismissals, update_dismissals
from dweather.errors import error_message, error_response
from dweather.fsutil import atomic_write, file_stamp
from dweather.geo import city_from_candidate, guess_city, host_country, resolve_city, search_cities
from dweather.layout_profiles import discover_project_profiles
from dweather.models import City, WeatherData
from dweather.network import lan_addresses, trusted_address
from dweather.paths import (
    PROJECT_ROOT,
    PROVIDER_KEY_NAME,
    config_root,
    configured_port,
    credential_path,
    credential_stamp,
    data_root,
    legacy_credential_paths,
    logs_root,
    prepare_data,
    settings_migration_pending,
)
from dweather.retention import DAY_SECONDS
from dweather.rolling_log import RollingLog
from dweather.startup import set_startup
from dweather.tile_lifecycle import launch_tile_action
from dweather.tile_message import build_message
from dweather.usage import LOG, configure_usage
from dweather.visual_crossing import cached_timeline, filter_alerts, normalize, timeline
from dweather.weather_art import city_is_day, plan_layers
from dweather.worker import Worker

ROOT = data_root()
CONFIG_PATH = config_root(ROOT) / "config.json"
WEB = Path(__file__).parent / "web"


config_lock = threading.Lock()


@contextlib.contextmanager
def forecast_guard(city_id: str):
    """Keep an in-flight refresh from restoring a removed city's cache."""
    with config_lock:
        yield any(city.id == city_id for city in load_config(CONFIG_PATH).cities)


cache = Cache(ROOT / "cache", forecast_guard=forecast_guard)
key_lock = threading.Lock()
credentials = ProviderCredentials()
key_verify_lock = threading.Lock()
notice_lock = threading.Lock()
key_validation: dict[str, tuple[str, float]] = {}
KEY_VERIFICATION_TTL = 900
KEY_VERIFICATION_COOLDOWN = 5
dismissal_lock = threading.Lock()
background_worker: Worker | None = None
primary_tile_lock = threading.Lock()
primary_tile_last = 0.0
primary_tile_key = None
primary_tile_inflight = False
running_server = None
control_token: str | None = None
control_path: Path | None = None
session_token = secrets.token_urlsafe(32)
IDLE_POLL_SECONDS = 1


def read_config() -> Config:
    """Return a snapshot for read-only callers; writes hold the lock across loading and saving."""
    with config_lock:
        return load_config(CONFIG_PATH)


def find_city(current: Config, city_id: str | None) -> City | None:
    return next((city for city in current.cities if city.id == city_id), None)


def cached_weather_entry(current: Config, city_id: str) -> CacheEntry | None:
    return cache.get(f"timeline:{current.units}:{city_id}", ttl_seconds=current.weather_ttl_seconds)


def normalize_for_cache(data: dict) -> WeatherData:
    forecast = normalize(data)
    days = tuple(replace(day, hours=tuple(day.hours)) for day in forecast.days)
    return replace(forecast, days=days, alerts=tuple(forecast.alerts))


class RequestActivity:
    """Track active HTTP requests and the last completion using a monotonic clock."""

    def __init__(self):
        self.active = 0
        self.last_activity = time.monotonic()

    def begin(self):
        self.active += 1
        self.last_activity = time.monotonic()

    def end(self):
        self.active -= 1
        self.last_activity = time.monotonic()

    def idle(self, seconds):
        return self.active == 0 and time.monotonic() - self.last_activity >= seconds


activity = RequestActivity()


def background_features_enabled(path: Path) -> bool | None:
    """Read the background policy without repairing settings."""
    try:
        return read_config_snapshot(path).background_enabled
    except OSError:
        return None


def idle_timeout_seconds(path: Path) -> int | None:
    """Read the timeout without repairing or writing settings."""
    try:
        minutes = read_config_snapshot(path).idle_minutes
    except OSError:
        return None
    return minutes * 60 if minutes is not None else None


async def stop_when_idle(server, tracker):
    while not server.should_exit:
        await asyncio.sleep(IDLE_POLL_SECONDS)
        timeout = await asyncio.to_thread(idle_timeout_seconds, CONFIG_PATH)
        if timeout and tracker.idle(timeout):
            enabled = await asyncio.to_thread(background_features_enabled, CONFIG_PATH)
            if enabled is False and tracker.idle(timeout):
                LOG.info("backend.stop.requested reason=idle timeout_seconds=%s", timeout)
                server.should_exit = True
                return


class ActivityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or path.startswith("/api/control/")
            or path in {"/api/health", "/api/background-status", "/api/tile/rendered", "/api/usage"}
        ):
            await self.app(scope, receive, send)
            return
        activity.begin()
        try:
            await self.app(scope, receive, send)
        finally:
            activity.end()


def remove_control_file(path: Path, token: str) -> None:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("token") == token:
            path.unlink(missing_ok=True)
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def expire_cache() -> None:
    with config_lock:
        try:
            if settings_migration_pending(ROOT, CONFIG_PATH):
                return
            current = load_config(CONFIG_PATH)
            cache.expire([city.id for city in current.cities])
        except (OSError, ValueError):
            LOG.warning("storage.cache_expiry_failed path=%s", cache.directory)


async def maintain_storage():
    while True:
        await asyncio.sleep(DAY_SECONDS)
        await asyncio.to_thread(expire_cache)
        if running_server is not None:
            await asyncio.to_thread(configure_usage(ROOT).stream.maintain)
            for stream in {sys.stdout, sys.stderr}:
                if isinstance(stream, RollingLog):
                    await asyncio.to_thread(stream.maintain)


@asynccontextmanager
async def lifespan(_app) -> AsyncIterator[None]:
    global background_worker, control_token, control_path
    configure_usage(ROOT, credential_key=lambda: credentials.key)
    prepare_data(ROOT)
    path = credential_path(ROOT)
    if PROVIDER_KEY_NAME in os.environ:
        LOG.warning("settings.ignored_inherited_credential path=%s", path)
    with key_lock:
        credentials.key = ""
        key_validation.clear()
        try:
            credentials.load(path)
        except (OSError, ValueError):
            LOG.warning("settings.credential_read_failed path=%s", path)
    with config_lock, contextlib.suppress(FutureConfigVersion):
        # Keep a newer file untouched; API reads report E_CONFIG_NEWER.
        load_config(CONFIG_PATH, repair=True)
    expire_cache()
    if running_server is not None:
        control_token = secrets.token_urlsafe(32)
        control_path = ROOT / f".dweather-control-{running_server.config.port}.json"
        atomic_write(control_path, json.dumps({"token": control_token}))
    background_worker = Worker(ROOT, cache, on_cycle=publish_primary_tile, credential_key=lambda: credentials.key)
    background_worker.start()
    activity.last_activity = time.monotonic()
    LOG.info("backend.initialized config=%s", CONFIG_PATH)
    idle_task = asyncio.create_task(stop_when_idle(running_server, activity)) if running_server else None
    storage_task = asyncio.create_task(maintain_storage())
    try:
        yield
    finally:
        storage_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await storage_task
        if idle_task:
            idle_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await idle_task
        background_worker.stop()
        background_worker = None
        if control_path and control_token:
            remove_control_file(control_path, control_token)
        control_token = None
        control_path = None


app = FastAPI(title="dWeather", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB), name="static")
app.add_middleware(ActivityMiddleware)


@app.exception_handler(HTTPException)
async def handle_http_error(request: Request, exc: HTTPException):
    code = {
        400: "E_INPUT",
        403: "E_CONTROL",
        404: "E_NOT_FOUND",
        409: "E_CONFLICT",
        500: "E_STORAGE",
        502: "E_PROVIDER",
        503: "E_CACHE",
    }.get(exc.status_code, "E_STORAGE")
    route = getattr(request.scope.get("route"), "path", "unmatched")
    LOG.log(
        logging.ERROR if exc.status_code >= 500 else logging.WARNING,
        "request.failed method=%s route=%s status=%s detail=%s",
        request.method, route, exc.status_code, exc.detail,
        exc_info=exc if exc.status_code >= 500 else None,
    )
    return error_response(code, f"route={route} exception={type(exc).__name__}", root=ROOT)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    issues = [(issue["loc"], issue["type"]) for issue in exc.errors()]
    return error_response("E_INPUT", f"method={request.method} path={request.url.path} issues={issues}", root=ROOT)


@app.exception_handler(FutureConfigVersion)
async def handle_future_config(request: Request, exc: FutureConfigVersion):
    return error_response("E_CONFIG_NEWER", root=ROOT)


@app.middleware("http")
async def local_guard(request: Request, call_next):
    host = request.headers.get("host", "").split(":")[0].lower()
    peer = request.client.host if request.client else ""
    valid_host = host in {"127.0.0.1", "localhost"} or host in await asyncio.to_thread(lan_addresses)
    if not trusted_address(peer) or not valid_host:
        response = error_response("E_HOST")
    else:
        origin = request.headers.get("origin")
        if origin and (
            urlsplit(origin).netloc != request.headers.get("host") or urlsplit(origin).scheme not in {"http", "https"}
        ):
            response = error_response("E_ORIGIN")
        elif request.method in {"POST", "PUT", "PATCH", "DELETE"} and not request.url.path.startswith("/api/control/"):
            supplied = request.headers.get("x-dweather-session", "")
            if not origin or not hmac.compare_digest(supplied, session_token):
                response = error_response("E_SESSION")
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
    path = request.url.path
    if response.status_code >= 400:
        LOG.warning("http.failed method=%s path=%s status=%s peer=%s", request.method, path, response.status_code, peer)
    elif path == "/api/bootstrap":
        LOG.info("ui.connected peer=%s", peer)
    elif request.method in {"POST", "DELETE"} and path.startswith(("/api/cities", "/api/location", "/api/cache/")):
        LOG.info("ui.action method=%s path=%s peer=%s", request.method, path, peer)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path in {"/api/bootstrap", "/api/key/reveal"}:
        response.headers["Cache-Control"] = "no-store"
    return response


class Query(BaseModel):
    query: str


class CandidateChoice(BaseModel):
    id: int


class CityOrder(BaseModel):
    ids: list[str]


class RefreshRequest(BaseModel):
    force: bool = False


class DismissalRequest(BaseModel):
    action: str
    kind: str
    city: str = ""
    key: str = ""
    end_epoch: float | None = None


def authorize_control(request: Request) -> None:
    supplied = request.headers.get("x-dweather-control", "")
    try:
        authorized = bool(control_token) and hmac.compare_digest(supplied, control_token)
    except TypeError:
        authorized = False
    if not authorized:
        raise HTTPException(403, "Control authorization required")


@app.get("/api/control/status")
def control_status(request: Request):
    authorize_control(request)
    return {"service": "dWeather", "managed": running_server is not None}


@app.post("/api/control/stop")
def control_stop(request: Request):
    authorize_control(request)
    if running_server is None:
        raise HTTPException(409, "This server cannot be stopped by the launcher")
    LOG.info("backend.stop.requested reason=launcher peer=%s", request.client.host if request.client else "")
    running_server.should_exit = True
    return {"ok": True}


@app.post("/api/key")
def save_api_key(payload: dict):
    key = payload.get("key")
    if isinstance(key, str):
        key = key.strip(" ")
    if not isinstance(key, str) or not key or len(key) > 1024 or any(not 33 <= ord(char) <= 126 for char in key):
        raise HTTPException(400, "Enter an API key using printable ASCII characters without spaces")
    path = credential_path(ROOT)
    try:
        with key_lock:
            credentials.save(path, key, legacy_paths=legacy_credential_paths(ROOT))
            key_validation.clear()
            _file_key_set.cache_clear()
            cache.credentials_changed()
            if background_worker:
                background_worker.wake()
    except (OSError, ValueError):
        LOG.warning("settings.credential_save_failed path=%s", path)
        raise HTTPException(500, "Could not save the API key") from None
    LOG.info("settings.changed field=api_key path=%s", path)
    return {"ok": True}


@app.post("/api/key/reveal")
def reveal_api_key():
    with key_lock:
        key = credentials.key
    if not key:
        return error_response("E_KEY_MISSING")
    return JSONResponse({"key": key}, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


def key_status() -> str:
    key = credentials.key
    if not key:
        return "missing"
    result = key_validation.get(hashlib.sha256(key.encode("utf-8")).hexdigest())
    if result and time.monotonic() - result[1] < KEY_VERIFICATION_TTL:
        return result[0]
    return "unverified"


@app.post("/api/key/verify")
def verify_api_key():
    """Verify the current key without returning it or logging provider URLs."""
    with key_verify_lock:
        return _verify_api_key()


def _verify_api_key():
    with key_lock:
        key = credentials.key
        if key:
            digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
            result = key_validation.get(digest)
            if result and time.monotonic() - result[1] < KEY_VERIFICATION_COOLDOWN:
                return {"status": result[0]}
    if not key:
        return {"status": "missing"}
    current = read_config()
    city = find_city(current, current.home_city)
    location = city.id if city else (current.cities[0].id if current.cities else "0,0")
    try:
        timeline(location, api_key=key, resolve_only=True)
        status = "valid"
    except RuntimeError as exc:
        status = "rejected" if str(exc) in {
            "Weather service returned HTTP 401", "Weather service returned HTTP 403"
        } else "unverified"
    except (OSError, ValueError, TypeError):
        status = "unverified"
    with key_lock:
        current_key = credentials.key
        if not hmac.compare_digest(current_key.encode("utf-8"), key.encode("utf-8")):
            return {"status": "unverified"}
        key_validation.clear()
        key_validation[hashlib.sha256(key.encode("utf-8")).hexdigest()] = (status, time.monotonic())
    return {"status": status}


def matching_city(cities: list[City], city: City) -> City | None:
    return next(
        (
            c
            for c in cities
            if c.id == city.id or (abs(c.latitude - city.latitude) < 0.05 and abs(c.longitude - city.longitude) < 0.05)
        ),
        None,
    )


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


def artwork_for(forecast):
    plan = plan_layers(
        forecast.current.conditions, forecast.current.icon, is_day=city_is_day(forecast.timezone, forecast.days)
    )
    return asdict(plan)


def weather_payload(forecast: WeatherData, current: Config) -> dict:
    data = asdict(forecast)
    data["artwork"] = artwork_for(forecast)
    data["alerts"] = [asdict(alert) for alert in filter_alerts(forecast.alerts, current.ignore_warning_words)]
    return data


@app.get("/api/config")
def config():
    snapshot = config_snapshot()
    return config_payload(snapshot.config(), snapshot)


def config_snapshot() -> ConfigSnapshot:
    with config_lock:
        return read_config_snapshot(CONFIG_PATH)


@lru_cache(maxsize=1)
def _file_key_set(path: Path, _stamp: tuple[int, ...] | None) -> bool:
    return _stamp is not None and bool(credentials.read(path))


@lru_cache(maxsize=1)
def _backup_paths(root: Path, _directory_stamp: tuple[int, ...]) -> tuple[Path, ...]:
    return (*root.glob("config.json.bad*"), *root.glob("config.json.premigration*"))


@lru_cache(maxsize=1)
def _backup_notice(config_mtime: float | None, backups: tuple[tuple[Path, float], ...]) -> str | None:
    corrupt = [item for item in backups if item[0].name.startswith("config.json.bad")
               and (config_mtime is None or item[1] > config_mtime)]
    if corrupt:
        latest, _ = max(reversed(corrupt), key=lambda item: item[1])
        return f"Invalid configuration backed up to {latest}; defaults loaded. (E_CONFIG_CORRUPT)"
    migrations = [item for item in backups if item[0].name.startswith("config.json.premigration")]
    if migrations:
        latest, _ = max(reversed(migrations), key=lambda item: item[1])
        return f"Settings upgraded; backup: {latest}."
    return None


def config_notice(snapshot: ConfigSnapshot) -> str | None:
    if snapshot.invalid:
        return error_message("E_CONFIG_CORRUPT", root=ROOT)
    root = CONFIG_PATH.parent.resolve()
    with notice_lock:
        try:
            paths = _backup_paths(root, file_stamp(root.stat()))
        except FileNotFoundError:
            return None
        backups = []
        for path in paths:
            with contextlib.suppress(FileNotFoundError):
                backups.append((path, path.stat().st_mtime))
        mtime = snapshot.mtime_ns / 1e9 if snapshot.mtime_ns is not None else None
        return _backup_notice(mtime, tuple(backups))


def config_payload(current: Config, snapshot: ConfigSnapshot) -> dict:
    data = asdict(current)
    data["cities"] = [{**asdict(city), "id": city.id} for city in current.cities]
    with key_lock:
        data["api_key_set"] = bool(credentials.key)
        data["api_key_status"] = key_status()
        path = credential_path(ROOT)
        try:
            data["api_key_file_set"] = _file_key_set(path, credential_stamp(path))
        except (OSError, ValueError):
            data["api_key_file_set"] = False
    data["config_notice"] = config_notice(snapshot)
    return data


@app.get("/api/background-status")
def background_status():
    code = (background_worker.error_code or "E_BACKGROUND") if background_worker and background_worker.error else None
    background_refresh = read_config().background_refresh
    data = {"service": "dWeather", "error": error_message(code) if code else None,
            "code": code, "background_refresh": background_refresh}
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/activity")
def page_activity():
    """An open dWeather page sends this presence request to remain connected."""
    return {"ok": True}


@app.post("/api/settings")
def settings(values: dict):
    allowed = {
        "units",
        "theme",
        "clock_format",
        "weather_background",
        "show_warnings",
        "warning_notifications",
        "ignore_warning_words",
        "background_refresh",
        "tile_backdrop",
        "tile_alerts",
        "refresh_minutes",
        "start_on_login",
        "home_city",
        "idle_shutdown_minutes",
        "auto_dismiss_seconds",
        "hidden_notice_seconds",
        "selected_city",
    }
    if values.keys() - allowed:
        raise HTTPException(400, "Unknown setting")
    with config_lock:
        current = load_config(CONFIG_PATH)
        tracked = values.keys() | {"idle_shutdown_minutes"}
        previous = {key: getattr(current, key) for key in tracked}
        old_startup = current.start_on_login
        was_background = current.background_refresh or current.warning_notifications
        for key, value in values.items():
            setattr(current, key, value)
        changed_startup = False
        try:
            current.validate()
            if "home_city" in values and current.home_city is not None:
                current.cities = [city for city in current.cities if city.id == current.home_city] + [
                    city for city in current.cities if city.id != current.home_city
                ]
            is_background = current.background_refresh or current.warning_notifications
            if is_background:
                current.idle_shutdown_minutes = 0
            elif was_background and values.keys() & {"background_refresh", "warning_notifications"}:
                current.idle_shutdown_minutes = 60
            if values.get("warning_notifications") and importlib.util.find_spec("windows_toasts") is None:
                raise ValueError("Windows notification support is not installed. Run uv sync first.")
            if "start_on_login" in values and current.start_on_login != old_startup:
                set_startup(current.start_on_login, PROJECT_ROOT)
                changed_startup = True
            try:
                save_config(CONFIG_PATH, current)
            except (OSError, ValueError):
                if changed_startup:
                    set_startup(old_startup, PROJECT_ROOT)
                raise
        except FutureConfigVersion:
            raise
        except (ValueError, TypeError, OSError, RuntimeError) as exc:
            LOG.exception("settings.save.failed path=%s fields=%s", CONFIG_PATH, sorted(values))
            raise HTTPException(400, str(exc)) from None
        changes = {
            key: {"before": previous[key], "after": getattr(current, key)}
            for key in sorted(tracked) if previous[key] != getattr(current, key)
        }
        if changes:
            LOG.info("settings.changed path=%s changes=%s", CONFIG_PATH, json.dumps(changes))
    if background_worker and values.keys() & {
        "background_refresh",
        "warning_notifications",
        "home_city",
        "refresh_minutes",
        "units",
        "ignore_warning_words",
    }:
        background_worker.wake()
    return {"ok": True, "idle_shutdown_minutes": current.idle_shutdown_minutes}


class BrowserUsage(BaseModel):
    event: Literal["panel.resize", "preference.changed", "ui.error", "ui.reconnected"]
    detail: str = Field(max_length=3500)
    timestamp: datetime


@app.post("/api/usage")
def browser_usage(event: BrowserUsage, request: Request):
    log = LOG.error if event.event == "ui.error" else LOG.info
    log("%s peer=%s browser_time=%s detail=%s", event.event, request.client.host if request.client else "",
        event.timestamp.isoformat(), json.dumps(event.detail))
    return {"ok": True}


@app.get("/api/tile")
def tile():
    return tile_payload(read_config())


def tile_payload(current: Config) -> dict:
    city = find_city(current, current.home_city)
    if city is None:
        raise HTTPException(404, "Choose a home city first")
    entry = cached_weather_entry(current, city.id)
    if not entry:
        raise HTTPException(404, "No cached weather for home city")
    try:
        forecast = normalize(entry.data)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(503, "Cached weather is invalid") from None
    daily = forecast.days[:5]
    days = []
    for item in daily:
        try:
            weekday = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"][date.fromisoformat(item.date).weekday()]
        except (ValueError, TypeError):
            weekday = None
        days.append(
            {
                "date": item.date,
                "weekday": weekday,
                "label": weekday,
                "icon": item.icon,
                "high": item.high,
                "low": item.low,
                "precip": item.precipitation_probability,
            }
        )
    c = forecast.current
    alerts = filter_alerts(forecast.alerts, current.ignore_warning_words) if current.show_warnings else []
    city_labels = saved_names(current.cities)
    return {
        "city": city_labels.get(city.id, city.name),
        "medium_city": medium_name(city, current.cities, city_labels),
        "condition": c.conditions,
        "icon": c.icon,
        "high": daily[0].high if daily else None,
        "low": daily[0].low if daily else None,
        "wind_direction": c.wind_direction,
        "wind_speed": c.wind_speed,
        "current": {
            "temp": c.temperature,
            "feels_like": c.feels_like,
            "humidity": c.humidity,
            "uv_index": c.uv_index,
            "condition": c.conditions,
            "icon": c.icon,
            "high": daily[0].high if daily else None,
            "low": daily[0].low if daily else None,
        },
        "advisory": {
            "count": len(alerts),
            "event": alerts[0].event if alerts else None,
            "headline": (alerts[0].headline or alerts[0].event) if alerts else None,
        },
        "artwork": artwork_for(forecast),
        "units": current.units,
        "days": days,
        "updated_at": entry.updated_at,
        "stale": entry.stale,
        "error": None,
    }


@app.get("/api/tile/rendered")
def rendered_tile(request: Request):
    """Return a short-lived, cache-only tile payload without contacting the provider."""
    try:
        local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    if not local:
        raise HTTPException(403, "Tile payload is available only on this computer")
    current = read_config()
    try:
        payload = json.loads(build_message(
            tile_payload(current), show_backdrop=current.tile_backdrop, show_alerts=current.tile_alerts
        ))
    except ValueError:
        raise HTTPException(404, "Cached weather is too old for the tile") from None
    payload["background_refresh"] = current.background_refresh
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


def save_city(city: City):
    with config_lock:
        current = load_config(CONFIG_PATH)
        existing = matching_city(current.cities, city)
        if existing:
            city = existing
        else:
            current.cities.append(city)
        if current.home_city is None:
            current.home_city = city.id
        save_config(CONFIG_PATH, current)
    return {**asdict(city), "id": city.id}


@app.post("/api/city-search")
def city_search(query: Query):
    if not query.query.strip() or len(query.query) > 200:
        raise HTTPException(400, "Enter a location between 1 and 200 characters")
    try:
        return {"results": search_cities(query.query.strip(), host_country=host_country())}
    except (KeyError, TypeError, ValueError, RuntimeError, OSError):
        raise HTTPException(502, "Location search is unavailable. Please try again.") from None


@app.post("/api/cities/choose")
def choose_city(choice: CandidateChoice):
    if choice.id <= 0:
        raise HTTPException(400, "Invalid location selection")
    try:
        city = city_from_candidate(choice.id)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError):
        raise HTTPException(502, "Could not retrieve the selected location. Please try again.") from None
    return save_city(city)


@app.post("/api/cities")
def add_city(query: Query):
    if not query.query.strip() or len(query.query) > 200:
        raise HTTPException(400, "Enter a location between 1 and 200 characters")
    try:
        city = resolve_city(query.query, api_key=credentials.key)
    except (KeyError, TypeError):
        raise HTTPException(502, "Weather service returned unexpected data") from None
    except (ValueError, RuntimeError, OSError) as exc:
        raise HTTPException(502, str(exc)) from None
    return save_city(city)


@app.post("/api/location")
def location():
    try:
        city = guess_city()
    except (ValueError, RuntimeError, OSError, TypeError):
        city = None
    if city is None:
        return None
    return save_city(city)


@app.post("/api/cities/reorder")
def reorder_cities(order: CityOrder):
    with config_lock:
        current = load_config(CONFIG_PATH)
        by_id = {city.id: city for city in current.cities}
        if len(order.ids) != len(by_id) or set(order.ids) != set(by_id):
            raise HTTPException(409, "City list changed; refresh and try again")
        current.cities = [by_id[city_id] for city_id in order.ids]
        save_config(CONFIG_PATH, current)
    return {"ok": True}


@app.delete("/api/cities/{city_id}")
def remove_city(city_id: str):
    with config_lock:
        current = load_config(CONFIG_PATH)
        city = find_city(current, city_id)
        if city is None:
            raise HTTPException(404, "City not found")
        current.cities.remove(city)
        if current.home_city == city.id:
            current.home_city = current.cities[0].id if current.cities else None
        if current.selected_city == city.id:
            current.selected_city = current.home_city
        save_config(CONFIG_PATH, current)
        failures = []
        try:
            cache.remove_city(city.id)
        except OSError:
            failures.append("cache")
        with dismissal_lock:
            try:
                read_dismissals(ROOT / "dismissals.json", current.hidden_notice_seconds, removed_city=city.id)
            except (OSError, ValueError):
                failures.append("dismissals")
        if failures:
            LOG.warning("storage.city_cleanup_failed city=%s stores=%s", city.id, ",".join(failures))
    return {"ok": True}


def publish_primary_tile():
    """Refresh the app-list tile from cache without contacting the weather provider."""
    global primary_tile_key, primary_tile_last, primary_tile_inflight
    try:
        current = read_config()
        if not current.home_city or (running_server is not None and not running_server.started):
            return
        entry = cached_weather_entry(current, current.home_city)
        if not entry:
            return
        key = (current.home_city, current.units, entry.updated_at, current.tile_backdrop,
               current.tile_alerts, current.show_warnings, tuple(current.ignore_warning_words))
        port = running_server.config.port if running_server is not None else configured_port()
        with primary_tile_lock:
            now = time.monotonic()
            if primary_tile_inflight or (key == primary_tile_key and now - primary_tile_last < 60):
                return
            primary_tile_inflight = True
        succeeded = False
        try:
            succeeded = launch_tile_action("primary", port)
        finally:
            with primary_tile_lock:
                if succeeded:
                    primary_tile_key, primary_tile_last = key, time.monotonic()
                primary_tile_inflight = False
    except (OSError, ValueError, TypeError):
        return


@app.get("/api/weather/{city_id}")
def weather(city_id: str):
    """Return cached weather without contacting the provider or writing a cache entry."""
    current = read_config()
    city = find_city(current, city_id)
    if city is None:
        raise HTTPException(404, "City not found")
    entry = cached_weather_entry(current, city.id)
    if entry is None:
        raise HTTPException(404, "No cached weather. Refresh the forecast.")
    try:
        data = weather_payload(normalize(entry.data), current)
        return {"weather": data, "updated_at": entry.updated_at, "stale": entry.stale, "error": None}
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, "Cached weather data is invalid. Refresh the forecast.") from None


@app.post("/api/weather/{city_id}/refresh")
def refresh_weather(city_id: str, request: RefreshRequest):
    current = read_config()
    city = find_city(current, city_id)
    if city is None:
        raise HTTPException(404, "City not found")
    try:
        result = cached_timeline(
            city, current.units, cache, force=request.force, api_key=credentials.key,
            ttl_seconds=current.weather_ttl_seconds,
        )
        data = weather_payload(normalize(result.data), current)
        failure = None
        if city.id == current.home_city and background_worker:
            background_worker.wake()
        if result.error:
            code = "E_AUTH" if "HTTP 401" in result.error or "HTTP 403" in result.error else "E_PROVIDER"
            failure = error_message(code)
        return {"weather": data, "updated_at": result.updated_at, "stale": result.stale, "error": failure}
    except (KeyError, TypeError):
        raise HTTPException(502, "Weather service returned unexpected data") from None
    except (ValueError, RuntimeError, OSError) as exc:
        raise HTTPException(502, str(exc)) from None


@app.get("/api/readings")
def readings():
    """Return cached current conditions only; never make a provider request."""
    current = read_config()
    return {"units": current.units, "readings": cached_readings(cached_forecasts(current))}


def cached_forecasts(current: Config) -> dict[str, CacheEntry]:
    return {
        city.id: entry
        for city in current.cities
        if (entry := cache.get_normalized(
            f"timeline:{current.units}:{city.id}", normalize_for_cache,
            ttl_seconds=current.weather_ttl_seconds,
        )) is not None
    }


def cached_readings(entries: dict[str, CacheEntry]) -> dict:
    return {
        city_id: {
            "current": asdict(entry.data.current), "timezone": entry.data.timezone, "stale": entry.stale,
        }
        for city_id, entry in entries.items()
    }


@app.get("/api/bootstrap")
def bootstrap():
    """Return initial preferences and cached weather without contacting the provider."""
    snapshot = config_snapshot()
    current = snapshot.config()
    preferences = config_payload(current, snapshot)
    entries = cached_forecasts(current)
    readings_by_city = cached_readings(entries)
    selected = current.home_city or current.selected_city or (current.cities[0].id if current.cities else None)
    entry = entries.get(selected) if selected else None
    cached_weather = None
    if entry:
        try:
            data = weather_payload(entry.data, current)
            cached_weather = {"weather": data, "updated_at": entry.updated_at, "stale": entry.stale, "error": None}
        except (KeyError, TypeError, ValueError):
            pass
    with dismissal_lock:
        try:
            dismissed = read_dismissals(ROOT / "dismissals.json", preferences["hidden_notice_seconds"], restart=True)
        except (OSError, ValueError):
            dismissed = None
    return {
        "config": preferences,
        "token": session_token,
        "dismissals": dismissed,
        "paths": {"dismissals": str((ROOT / "dismissals.json").resolve())},
        "readings": readings_by_city,
        "weather": cached_weather,
        "layout_profiles": discover_project_profiles(PROJECT_ROOT),
    }


@app.post("/api/dismissals")
def dismissals(request: DismissalRequest):
    restore_seconds = read_config().hidden_notice_seconds
    with dismissal_lock:
        try:
            return update_dismissals(
                ROOT / "dismissals.json", request.action, request.kind, request.city, request.key,
                restore_seconds, end_epoch=request.end_epoch,
            )
        except (ValueError, OSError) as exc:
            raise HTTPException(500, "Could not save dismissal.") from exc


@app.post("/api/cache/clear")
def clear_cache():
    cache.clear()
    return {"ok": True}


def main():
    import uvicorn

    handler = configure_usage(ROOT, credential_key=lambda: credentials.key)
    source = os.environ.get("DWEATHER_LAUNCH_SOURCE", "login" if sys.argv[0] == "-c" else "direct")
    try:
        run_backend(uvicorn, source, handler)
    except (Exception, SystemExit):
        LOG.exception("backend.failed source=%s project=%s data=%s", source, PROJECT_ROOT, ROOT)
        raise


def run_backend(uvicorn, source, handler):
    global running_server
    LOG.info("backend.starting source=%s project=%s data=%s executable=%s", source, PROJECT_ROOT, ROOT, sys.executable)
    prepare_data(ROOT)
    with contextlib.ExitStack() as redirects:
        background = os.environ.get("DWEATHER_BACKGROUND") == "1"
        if sys.stdout is None or sys.stderr is None or background:
            log_file = RollingLog(logs_root(ROOT) / "dweather.log", archive_dir=logs_root(ROOT))
            log_file.maintain()
            if sys.stdout is None or background:
                redirects.enter_context(contextlib.redirect_stdout(log_file))
            if sys.stderr is None or background:
                redirects.enter_context(contextlib.redirect_stderr(log_file))
        running_server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=configured_port()))
        uvicorn_log = logging.getLogger("uvicorn.error")
        uvicorn_log.addHandler(handler)
        try:
            running_server.run()
        finally:
            uvicorn_log.removeHandler(handler)
            LOG.info("backend.exited started=%s port=%s", running_server.started, running_server.config.port)
            running_server = None


if __name__ == "__main__":
    main()
