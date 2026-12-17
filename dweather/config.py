"""Validated JSON preferences, written atomically."""

import contextlib
import json
import os
import shutil
import tempfile
import threading
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dotenv import dotenv_values, set_key

from dweather.fsutil import atomic_write, file_identity, file_stamp
from dweather.models import City
from dweather.paths import PROVIDER_KEY_NAME, credential_stamp, credential_write_lock


class ProviderCredentials:
    """The service-owned credential, separate from serialized preferences."""

    def __init__(self):
        self.key = ""

    def load(self, path: Path) -> None:
        self.key = self.read(path)

    @staticmethod
    def read(path: Path) -> str:
        stamp = credential_stamp(path)
        if stamp is None:
            return ""
        with path.open(encoding="utf-8") as source:
            if file_identity(os.fstat(source.fileno())) != stamp[:4]:
                raise OSError("Credential file changed before reading")
            value = dotenv_values(stream=source, interpolate=False).get(PROVIDER_KEY_NAME)
        if credential_stamp(path) != stamp:
            raise OSError("Credential file changed during reading")
        return (value or "").strip()

    def save(self, path: Path, key: str, *, legacy_paths: tuple[Path, ...] = ()) -> None:
        with credential_write_lock(path):
            previous = credential_stamp(path)
            if previous is None and any(credential_stamp(legacy) is not None for legacy in legacy_paths):
                raise OSError("Resolve the pending legacy credential migration before saving")
            descriptor, pending_name = tempfile.mkstemp(dir=path.parent, prefix=".credentials-")
            pending = Path(pending_name)
            try:
                with os.fdopen(descriptor, "wb") as stage:
                    if previous is not None:
                        with path.open("rb") as source:
                            if file_identity(os.fstat(source.fileno())) != previous[:4]:
                                raise OSError("Credential file changed before copying")
                            shutil.copyfileobj(source, stage)
                set_key(pending, PROVIDER_KEY_NAME, key, quote_mode="always")
                if self.read(pending) != key:
                    raise ValueError("Credential could not be saved losslessly")
                with pending.open("r+b") as written:
                    os.fsync(written.fileno())
                if credential_stamp(path) != previous:
                    raise OSError("Credential file changed before saving")
                if previous is None and os.name != "nt":
                    os.link(pending, path)
                elif previous is None:
                    pending.rename(path)
                else:
                    pending.replace(path)
            finally:
                pending.unlink(missing_ok=True)
        self.key = key


@dataclass
class Config:
    version: int = 1
    cities: list[City] = field(default_factory=list)
    home_city: str | None = None
    selected_city: str | None = None
    units: str = "imperial"
    theme: str = "system"
    clock_format: str = "system"
    weather_background: str = "cards"
    show_warnings: bool = True
    warning_notifications: bool = False
    ignore_warning_words: list[str] = field(default_factory=list)
    background_refresh: bool = False
    tile_backdrop: bool = True
    tile_alerts: bool = True
    refresh_minutes: int = 60
    start_on_login: bool = False
    idle_shutdown_minutes: int = 60
    auto_dismiss_seconds: int = 60
    hidden_notice_seconds: int = 0

    @property
    def weather_ttl_seconds(self) -> int:
        return self.refresh_minutes * 60

    def validate(self) -> None:
        if self.version != 1:
            raise ValueError("Unsupported configuration version")
        if self.units not in {"imperial", "metric"} or self.theme not in {"dark", "light", "system"}:
            raise ValueError("Invalid units or theme")
        if self.weather_background not in {"off", "cards", "page"}:
            raise ValueError("Invalid weather background")
        if self.clock_format not in {"system", "12h", "24h"}:
            raise ValueError("Invalid clock format")
        if type(self.refresh_minutes) is not int or not 15 <= self.refresh_minutes <= 1440:
            raise ValueError("refresh_minutes must be between 15 and 1440")
        if type(self.idle_shutdown_minutes) is not int or (
            self.idle_shutdown_minutes != 0 and not 5 <= self.idle_shutdown_minutes <= 1440
        ):
            raise ValueError("idle_shutdown_minutes must be 0 or between 5 and 1440")
        if type(self.auto_dismiss_seconds) is not int or not 0 <= self.auto_dismiss_seconds <= 3600:
            raise ValueError("auto_dismiss_seconds must be between 0 and 3600")
        if type(self.hidden_notice_seconds) is not int or not 0 <= self.hidden_notice_seconds <= 604800:
            raise ValueError("hidden_notice_seconds must be between 0 and 604800")
        for key in ("show_warnings", "warning_notifications", "background_refresh", "start_on_login",
                    "tile_backdrop", "tile_alerts"):
            if type(getattr(self, key)) is not bool:
                raise ValueError(f"{key} must be a boolean")
        if not all(isinstance(word, str) for word in self.ignore_warning_words):
            raise ValueError("ignore_warning_words must contain strings")
        for city in self.cities:
            if (
                not isinstance(city.name, str)
                or not city.name
                or not -90 <= city.latitude <= 90
                or not -180 <= city.longitude <= 180
            ):
                raise ValueError("Invalid city")
        if self.home_city is not None and self.home_city not in [c.id for c in self.cities]:
            raise ValueError("home_city must match a saved city")
        if self.selected_city is not None and self.selected_city not in [c.id for c in self.cities]:
            raise ValueError("selected_city must match a saved city")


class FutureConfigVersion(ValueError):
    """A newer app wrote settings this version cannot safely change."""


@dataclass(frozen=True)
class ConfigSnapshot:
    _config: Config | None = field(default=None, repr=False)
    mtime_ns: int | None = None
    invalid: bool = False
    future_version: str | None = None
    idle_minutes: int | None = 60
    background_enabled: bool | None = False

    def config(self) -> Config:
        if self.future_version is not None:
            raise FutureConfigVersion(self.future_version)
        return deepcopy(self._config) if self._config is not None else Config()


_snapshot_lock = threading.Lock()
_cached_snapshot: tuple[Path, tuple[int, ...], ConfigSnapshot] | None = None


def _decode_snapshot(data, mtime_ns: int) -> ConfigSnapshot:
    # Idle policy has historically accepted valid flags from otherwise invalid settings.
    timeout = enabled = None
    if isinstance(data, dict):
        minutes = data.get("idle_shutdown_minutes", 60)
        if type(minutes) is int and (minutes == 0 or 5 <= minutes <= 1440):
            timeout = minutes
        refresh = data.get("background_refresh", False)
        notifications = data.get("warning_notifications", False)
        if type(refresh) is bool and type(notifications) is bool:
            enabled = refresh or notifications
    try:
        config, _ = _decode_config(data)
        return ConfigSnapshot(config, mtime_ns, idle_minutes=timeout, background_enabled=enabled)
    except FutureConfigVersion as exc:
        return ConfigSnapshot(
            mtime_ns=mtime_ns, future_version=str(exc), idle_minutes=timeout, background_enabled=enabled,
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return ConfigSnapshot(mtime_ns=mtime_ns, invalid=True, idle_minutes=timeout, background_enabled=enabled)


def read_config_snapshot(path: Path) -> ConfigSnapshot:
    """Read and validate the file once per identity, keeping the cached config private."""
    global _cached_snapshot
    path = path.resolve()
    with _snapshot_lock:
        try:
            stamp = file_stamp(path.stat())
            if _cached_snapshot is not None and _cached_snapshot[:2] == (path, stamp):
                return _cached_snapshot[2]
            with path.open(encoding="utf-8") as source:
                opened = os.fstat(source.fileno())
                try:
                    data = json.load(source)
                    snapshot = _decode_snapshot(data, opened.st_mtime_ns)
                except ValueError:
                    data = None
                    snapshot = _decode_snapshot(None, opened.st_mtime_ns)
                unchanged = file_stamp(opened) == file_stamp(os.fstat(source.fileno()))
            _cached_snapshot = None
            # Older writers edit unversioned files in place, sometimes within a single
            # filesystem tick. Current settings are published by atomic replacement.
            legacy = isinstance(data, dict) and data.get("version", 0) == 0
            if not legacy and unchanged and file_identity(opened) == stamp[:4]:
                # Windows can report different ctimes for a handle and its path.
                with contextlib.suppress(OSError):
                    if stamp == file_stamp(path.stat()):
                        _cached_snapshot = (path, stamp, snapshot)
            return snapshot
        except FileNotFoundError:
            _cached_snapshot = None
            return ConfigSnapshot()


def _invalidate_snapshot(path: Path) -> None:
    global _cached_snapshot
    path = path.resolve()
    with _snapshot_lock:
        if _cached_snapshot is not None and _cached_snapshot[0] == path:
            _cached_snapshot = None


def _migrate_v0(data: dict) -> dict:
    migrated = dict(data)
    migrated.pop("font", None)
    migrated["version"] = 1
    return migrated


MIGRATIONS = {0: _migrate_v0}


def _backup_path(path: Path, suffix: str) -> Path:
    backup = path.with_name(path.name + suffix)
    index = 1
    while backup.exists():
        backup = path.with_name(path.name + f"{suffix}.{index}")
        index += 1
    return backup


def _decode_config(data: dict) -> tuple[Config, int]:
    if not isinstance(data, dict):
        raise ValueError("Invalid configuration")
    version = data.get("version", 0)
    if type(version) is not int or version < 0:
        raise ValueError("Invalid configuration version")
    if version > 1:
        raise FutureConfigVersion("Configuration was created by a newer dWeather version")
    original_version = version
    data = dict(data)
    while version < 1:
        data = MIGRATIONS[version](data)
        version = data["version"]
    data.pop("font", None)
    data["cities"] = [City(**city) for city in data.get("cities", [])]
    if original_version == 0 and data.get("home_city") and not any(c.id == data["home_city"] for c in data["cities"]):
        matches = [c for c in data["cities"] if c.name == data["home_city"]]
        data["home_city"] = matches[0].id if matches else (data["cities"][0].id if data["cities"] else None)
    config = Config(**data)
    config.validate()
    return config, original_version


def load_config(path: Path, *, repair: bool = False) -> Config:
    """Read without writes by default; migration and recovery happen at startup."""
    if not repair:
        return read_config_snapshot(path).config()
    if not path.exists():
        return Config()
    try:
        config, original_version = _decode_config(json.loads(path.read_text(encoding="utf-8")))
        if original_version == 0:
            shutil.copy2(path, _backup_path(path, ".premigration"))
            save_config(path, config, backup_legacy=False)
        return config
    except FutureConfigVersion:
        raise
    except (ValueError, TypeError, KeyError, AttributeError):
        path.replace(_backup_path(path, ".bad"))
        _invalidate_snapshot(path)
        return Config()


def config_is_invalid(path: Path) -> bool:
    """Inspect configuration without modifying it; future versions remain errors."""
    try:
        snapshot = read_config_snapshot(path)
    except OSError:
        return True
    if snapshot.future_version is not None:
        raise FutureConfigVersion(snapshot.future_version)
    return snapshot.invalid


def save_config(path: Path, config: Config, *, backup_legacy: bool = True) -> None:
    config.validate()
    if path.exists():
        try:
            _, version = _decode_config(json.loads(path.read_text(encoding="utf-8")))
        except FutureConfigVersion:
            raise
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError("Invalid configuration; restart to recover it") from None
        if version == 0 and backup_legacy:
            shutil.copy2(path, _backup_path(path, ".premigration"))
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(asdict(config), indent=2, ensure_ascii=False) + "\n")
    _invalidate_snapshot(path)
