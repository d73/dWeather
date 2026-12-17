"""Disk cache with explicit freshness metadata."""

import contextlib
import hashlib
import json
import math
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dweather.fsutil import atomic_write, file_identity, file_stamp
from dweather.retention import WEEK_SECONDS

FORECAST_UNITS = ("imperial", "metric")


@dataclass(frozen=True)
class CacheEntry:
    data: Any
    updated_at: float
    stale: bool
    error: str | None = None


class Cache:
    def __init__(self, directory: Path, ttl_seconds: int = 1800, *, forecast_guard=None):
        if ttl_seconds <= 0:
            raise ValueError("TTL must be positive")
        self.directory = directory
        self.ttl_seconds = ttl_seconds
        self.forecast_guard = forecast_guard
        self.failures: dict[str, tuple[float, str]] = {}
        self.credential_generation = 0
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._validated_files: dict[str, tuple[Path, tuple[int, int, int, int], int]] = {}
        self._normalized: dict[str, tuple[Path, tuple[int, ...], CacheEntry | None]] = {}
        self._disk_lock = threading.Lock()

    def lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    def _path(self, key: str) -> Path:
        return self.directory / (hashlib.sha256(key.encode()).hexdigest() + ".json")

    def get(self, key: str, now: float | None = None, *, ttl_seconds: int | None = None) -> CacheEntry | None:
        with self._disk_lock:
            try:
                entry = self._read(self._path(key))
            except OSError:
                return None
        return self._with_freshness(entry, now, ttl_seconds)

    def get_normalized(self, key: str, normalize, *, ttl_seconds: int | None = None) -> CacheEntry | None:
        """Memoize deterministic forecast data; evaluate freshness for each read."""
        with self._disk_lock:
            try:
                path = self._path(key).resolve()
                stamp = file_stamp(path.stat())
            except OSError:
                self._normalized.pop(key, None)
                return None
            cached = self._normalized.get(key)
            if cached is not None and cached[:2] == (path, stamp):
                entry = cached[2]
            else:
                self._normalized.pop(key, None)
                try:
                    entry = self._read(path)
                except OSError:
                    return None
                if entry is not None:
                    try:
                        entry = CacheEntry(normalize(entry.data), entry.updated_at, False)
                    except (KeyError, TypeError, ValueError):
                        entry = None
                with contextlib.suppress(OSError):
                    if stamp == file_stamp(path.stat()):
                        self._normalized[key] = (path, stamp, entry)
        return self._with_freshness(entry, None, ttl_seconds)

    def _with_freshness(
        self, entry: CacheEntry | None, now: float | None, ttl_seconds: int | None
    ) -> CacheEntry | None:
        if entry is None:
            return None
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        stale = (time.time() if now is None else now) - entry.updated_at >= ttl
        return CacheEntry(entry.data, entry.updated_at, stale, entry.error)

    @staticmethod
    def _payload(path: Path) -> dict | None:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError, RecursionError):
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _read(path: Path) -> CacheEntry | None:
        try:
            payload = Cache._payload(path)
            if payload is None:
                return None
            if type(payload.get("version", 0)) is not int or payload.get("version", 0) not in {0, 1}:
                return None
            updated = float(payload["updated_at"])
            if not math.isfinite(updated) or updated < 0:
                return None
            return CacheEntry(payload["data"], updated, False)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return None

    def put(self, key: str, data: Any, now: float | None = None) -> CacheEntry:
        updated = time.time() if now is None else now
        if not math.isfinite(updated) or updated < 0:
            raise ValueError("Invalid cache timestamp")
        with self._disk_lock:
            return self._put_locked(key, data, updated)

    def _put_locked(self, key: str, data: Any, updated: float) -> CacheEntry:
        path = self._path(key).absolute()
        try:
            current = path.stat()
        except FileNotFoundError:
            current = None
        if current is None or self._validated_files.get(key) != (
            path, file_identity(current), current.st_ctime_ns
        ):
            self._validated_files.pop(key, None)
            existing = self._payload(path)
            if isinstance(existing, dict) and type(existing.get("version")) is int and existing["version"] > 1:
                raise ValueError("Cache was created by a newer dWeather version")
            if isinstance(existing, dict) and existing.get("version", 0) == 0:
                backup = path.with_suffix(".json.premigration")
                if not backup.exists():
                    shutil.copy2(path, backup)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"version": 1, "updated_at": updated, "data": data})
        written = atomic_write(path, text)
        self._normalized.pop(key, None)
        self._validated_files.pop(key, None)
        # Rename can change ctime. Learn the new ctime only if our file is still at the target.
        with contextlib.suppress(OSError):
            current = path.stat()
            if written.st_ino and file_identity(written) == file_identity(current):
                self._validated_files[key] = (path, file_identity(current), current.st_ctime_ns)
        return CacheEntry(data, updated, False)

    def put_forecast(self, city_id: str, key: str, data: Any) -> CacheEntry:
        guard = self.forecast_guard(city_id) if self.forecast_guard else contextlib.nullcontext(True)
        with guard as configured:
            if configured:
                return self.put(key, data)
        return CacheEntry(data, time.time(), False)

    def expire(self, city_ids: list[str], *, now: float | None = None) -> None:
        cutoff = (time.time() if now is None else now) - WEEK_SECONDS
        protected = {self._path(f"timeline:{units}:{city_id}") for city_id in city_ids for units in FORECAST_UNITS}
        error = None
        with self._disk_lock:
            for path in self.directory.glob("*.json"):
                if path in protected:
                    continue
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    error = exc
        if error:
            raise error

    def remove_city(self, city_id: str) -> None:
        error = None
        with self._disk_lock:
            for units in FORECAST_UNITS:
                key = f"timeline:{units}:{city_id}"
                self.failures.pop(key, None)
                self._validated_files.pop(key, None)
                self._normalized.pop(key, None)
                path = self._path(key)
                for target in (path, path.with_suffix(".json.premigration")):
                    try:
                        target.unlink(missing_ok=True)
                    except OSError as exc:
                        error = exc
        if error:
            raise error

    def clear(self) -> None:
        self.failures.clear()
        with self._disk_lock:
            self._validated_files.clear()
            self._normalized.clear()
            if self.directory.exists():
                for path in self.directory.glob("*.json*"):
                    path.unlink()

    def record_failure(self, key: str, generation: int, until: float, error: str) -> None:
        with self._locks_guard:
            if generation == self.credential_generation:
                self.failures[key] = (until, error)

    def credentials_changed(self) -> None:
        with self._locks_guard:
            self.credential_generation += 1
            self.failures.clear()
