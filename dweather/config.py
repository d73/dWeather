"""Validated JSON preferences, written atomically."""

import json
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dweather.models import City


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
    if not path.exists():
        return Config()
    try:
        config, original_version = _decode_config(json.loads(path.read_text(encoding="utf-8")))
        if repair and original_version == 0:
            shutil.copy2(path, _backup_path(path, ".premigration"))
            save_config(path, config, backup_legacy=False)
        return config
    except FutureConfigVersion:
        raise
    except (ValueError, TypeError, KeyError, AttributeError):
        if repair:
            path.replace(_backup_path(path, ".bad"))
        return Config()


def config_is_invalid(path: Path) -> bool:
    """Inspect configuration without modifying it; future versions remain errors."""
    try:
        _decode_config(json.loads(path.read_text(encoding="utf-8")))
        return False
    except FileNotFoundError:
        return False
    except FutureConfigVersion:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return True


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
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
            temp_name = temp.name
            json.dump(asdict(config), temp, indent=2, ensure_ascii=False)
            temp.write("\n")
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
