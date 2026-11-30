"""Disk cache with explicit freshness metadata."""

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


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

    def lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    def _path(self, key: str) -> Path:
        return self.directory / (hashlib.sha256(key.encode()).hexdigest() + ".json")

    def get(self, key: str, now: float | None = None) -> CacheEntry | None:
        try:
            payload = json.loads(self._path(key).read_text(encoding="utf-8"))
            if type(payload.get("version", 0)) is not int or payload.get("version", 0) not in {0, 1}:
                return None
            updated = float(payload["updated_at"])
            if updated < 0:
                return None
            return CacheEntry(
                payload["data"], updated, (time.time() if now is None else now) - updated >= self.ttl_seconds
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None

    def put(self, key: str, data: Any, now: float | None = None) -> CacheEntry:
        updated = time.time() if now is None else now
        try:
            existing = json.loads(self._path(key).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            existing = None
        if isinstance(existing, dict) and type(existing.get("version")) is int and existing["version"] > 1:
            raise ValueError("Cache was created by a newer dWeather version")
        if isinstance(existing, dict) and existing.get("version", 0) == 0:
            backup = self._path(key).with_suffix(".json.premigration")
            if not backup.exists():
                shutil.copy2(self._path(key), backup)
        self.directory.mkdir(parents=True, exist_ok=True)
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory, delete=False) as temp:
                temp_name = temp.name
                json.dump({"version": 1, "updated_at": updated, "data": data}, temp)
            os.replace(temp_name, self._path(key))
        finally:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
        return CacheEntry(data, updated, False)

    def clear(self) -> None:
        self.failures.clear()
        if self.directory.exists():
            for path in self.directory.glob("*.json*"):
                path.unlink()

    def credentials_changed(self) -> None:
        self.credential_generation += 1
        self.failures.clear()
