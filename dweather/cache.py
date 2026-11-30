"""Disk cache with explicit freshness metadata."""

import contextlib
import hashlib
import json
import os
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dweather.fsutil import atomic_write


def _file_identity(stat: os.stat_result) -> tuple[int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


@dataclass(frozen=True)
class CacheEntry:
    data: Any
    updated_at: float
    stale: bool
    error: str | None = None


class Cache:
    def __init__(self, directory: Path, ttl_seconds: int = 1800):
        if ttl_seconds <= 0:
            raise ValueError("TTL must be positive")
        self.directory = directory
        self.ttl_seconds = ttl_seconds
        self.failures: dict[str, tuple[float, str]] = {}
        self.credential_generation = 0
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._validated_files: dict[str, tuple[Path, tuple[int, int, int, int], int]] = {}

    def lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    def _path(self, key: str) -> Path:
        return self.directory / (hashlib.sha256(key.encode()).hexdigest() + ".json")

    def get(self, key: str, now: float | None = None, *, ttl_seconds: int | None = None) -> CacheEntry | None:
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        try:
            payload = json.loads(self._path(key).read_text(encoding="utf-8"))
            if type(payload.get("version", 0)) is not int or payload.get("version", 0) not in {0, 1}:
                return None
            updated = float(payload["updated_at"])
            if updated < 0:
                return None
            return CacheEntry(
                payload["data"], updated, (time.time() if now is None else now) - updated >= ttl
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None

    def put(self, key: str, data: Any, now: float | None = None) -> CacheEntry:
        updated = time.time() if now is None else now
        path = self._path(key).absolute()
        try:
            current = path.stat()
        except FileNotFoundError:
            current = None
        if current is None or self._validated_files.get(key) != (
            path, _file_identity(current), current.st_ctime_ns
        ):
            self._validated_files.pop(key, None)
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except (FileNotFoundError, json.JSONDecodeError):
                existing = None
            if isinstance(existing, dict) and type(existing.get("version")) is int and existing["version"] > 1:
                raise ValueError("Cache was created by a newer dWeather version")
            if isinstance(existing, dict) and existing.get("version", 0) == 0:
                backup = path.with_suffix(".json.premigration")
                if not backup.exists():
                    shutil.copy2(path, backup)
        path.parent.mkdir(parents=True, exist_ok=True)
        written = atomic_write(path, json.dumps({"version": 1, "updated_at": updated, "data": data}))
        self._validated_files.pop(key, None)
        # Rename can change ctime. Learn the new ctime only if our file is still at the target.
        with contextlib.suppress(OSError):
            current = path.stat()
            if written.st_ino and _file_identity(written) == _file_identity(current):
                self._validated_files[key] = (path, _file_identity(current), current.st_ctime_ns)
        return CacheEntry(data, updated, False)

    def clear(self) -> None:
        self.failures.clear()
        self._validated_files.clear()
        if self.directory.exists():
            for path in self.directory.glob("*.json*"):
                path.unlink()

    def credentials_changed(self) -> None:
        self.credential_generation += 1
        self.failures.clear()
