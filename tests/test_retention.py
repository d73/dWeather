import json
import logging
import os
import time
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from dweather import paths, server
from dweather.cache import Cache
from dweather.config import Config, save_config
from dweather.dismissals import update_dismissals
from dweather.models import City
from dweather.retention import LOG_ARCHIVE_SECONDS, LOG_MAX_BYTES, WEEK_SECONDS
from dweather.rolling_log import RollingLog
from dweather.visual_crossing import cached_timeline


def test_size_rotation_preserves_previous_output(tmp_path):
    path = tmp_path / "dweather.log"
    before = b"a" * (LOG_MAX_BYTES - 1)
    path.write_bytes(before)
    RollingLog(path).write("after")

    archive, = (tmp_path / "logs").glob("*.zip")
    with ZipFile(archive) as zipped:
        assert zipped.read(path.name) == before
    assert path.read_text() == "after"
    RollingLog(path).maintain()
    assert list((tmp_path / "logs").iterdir()) == [archive]


def test_log_age_survives_writes_and_restarts(tmp_path, monkeypatch):
    path = tmp_path / "usage.log"
    now = time.time()
    monkeypatch.setattr("dweather.rolling_log.time.time", lambda: now)
    RollingLog(path).write("first")
    now += WEEK_SECONDS - 1
    RollingLog(path).write("second")
    assert path.read_text() == "firstsecond"

    now += 1
    RollingLog(path).write("rotated")
    archive, = (tmp_path / "logs").glob("*.zip")
    with ZipFile(archive) as zipped:
        assert zipped.read(path.name) == b"firstsecond"
    assert path.read_text() == "rotated"


def test_archive_expiry_is_scoped_and_idempotent(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    old = logs / "usage.log.1.test.zip"
    recent = logs / "usage.log.2.test.zip"
    unrelated = logs / "other.zip"
    for path in (old, recent, unrelated):
        path.touch()
    past = time.time() - LOG_ARCHIVE_SECONDS - 1
    for path in (old, unrelated):
        os.utime(path, (past, past))

    for _ in range(2):
        RollingLog(tmp_path / "usage.log").maintain()
        assert set(logs.iterdir()) == {recent, unrelated}


@pytest.mark.skipif(os.name != "nt", reason="Windows denies rename of an open file")
def test_locked_log_is_appended_then_rotated(tmp_path):
    path = tmp_path / "dweather.log"
    path.write_text("before")
    old = time.time() - WEEK_SECONDS - 1
    os.utime(path, (old, old))
    stream = RollingLog(path)
    with path.open("rb"):
        stream.write(" during")
        assert path.read_text() == "before during"

    stream.write("after")
    archive, = (tmp_path / "logs").glob("*.zip")
    with ZipFile(archive) as zipped:
        assert zipped.read(path.name) == b"before during"
    assert path.read_text() == "after"


def configure_server(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "launch_tile_action", lambda *_: False)
    monkeypatch.setattr("dweather.worker.notify_new", lambda *_: 0)
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "CONFIG_PATH", tmp_path / "config.json")
    cache = Cache(tmp_path / "cache", forecast_guard=server.forecast_guard)
    monkeypatch.setattr(server, "cache", cache)
    city = City("Configured", 1, 2)
    save_config(server.CONFIG_PATH, Config(cities=[city], home_city=city.id, selected_city=city.id))
    return city, cache


def client():
    return TestClient(
        server.app, base_url="http://localhost", client=("127.0.0.1", 12345),
        headers={"origin": "http://localhost", "x-dweather-session": server.session_token},
    )


def test_startup_expires_old_unconfigured_cache_only(tmp_path, monkeypatch):
    city, cache = configure_server(tmp_path, monkeypatch)
    keys = [f"timeline:{units}:{city.id}" for units in ("imperial", "metric")]
    keys += ["timeline:imperial:old", "timeline:metric:recent"]
    for key in keys:
        cache.put(key, {})
    old = time.time() - WEEK_SECONDS - 1
    for key in keys[:-1]:
        os.utime(cache._path(key), (old, old))

    for _ in range(2):
        with client():
            assert not cache._path(keys[-2]).exists()
            assert all(cache._path(key).exists() for key in (*keys[:2], keys[-1]))


def test_removal_cleans_city_stores_without_touching_other_data(tmp_path, monkeypatch):
    city, cache = configure_server(tmp_path, monkeypatch)
    keys = [f"timeline:{units}:{city.id}" for units in ("imperial", "metric")]
    other = "timeline:imperial:other"
    for key in (*keys, other):
        cache.put(key, {})
    backup = cache._path(keys[0]).with_suffix(".json.premigration")
    backup.touch()
    dismissals = tmp_path / "dismissals.json"
    update_dismissals(dismissals, "dismiss", "alert", city.id, "wind", end_epoch=time.time() + 600)
    update_dismissals(dismissals, "dismiss", "alert", "other", "rain")
    update_dismissals(dismissals, "dismiss", "notice", "", "upgrade")
    alert_state = tmp_path / "alert-state.json"
    notification_history = '{"version":1,"sent":["opaque-hash"]}'
    alert_state.write_text(notification_history)

    with client() as http:
        assert http.delete(f"/api/cities/{city.id}").status_code == 200
        assert http.delete(f"/api/cities/{city.id}").status_code == 404

    assert all(not cache._path(key).exists() for key in keys)
    assert not backup.exists()
    assert cache._path(other).exists()
    saved = json.loads(dismissals.read_text())
    assert saved["alerts"] == {"other": ["rain"]}
    assert saved["alert_expiries"] == {}
    assert saved["notices"] == ["upgrade"]
    assert alert_state.read_text() == notification_history


def test_removal_logs_once_and_finishes_other_cleanup(tmp_path, monkeypatch, caplog):
    city, cache = configure_server(tmp_path, monkeypatch)
    retained = cache._path(f"timeline:imperial:{city.id}")
    removed = cache._path(f"timeline:metric:{city.id}")
    for units in ("imperial", "metric"):
        cache.put(f"timeline:{units}:{city.id}", {})
    dismissals = tmp_path / "dismissals.json"
    update_dismissals(dismissals, "dismiss", "alert", city.id, "wind")
    original = Path.unlink

    def locked(path, *args, **kwargs):
        if path == retained:
            raise PermissionError("cache in use")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked)
    with client() as http, caplog.at_level(logging.WARNING):
        assert http.delete(f"/api/cities/{city.id}").status_code == 200
    assert retained.exists()
    assert not removed.exists()
    assert json.loads(dismissals.read_text())["alerts"] == {}
    assert server.read_config().cities == []
    assert sum("storage.city_cleanup_failed" in record.message for record in caplog.records) == 1


def test_forecast_that_finishes_after_removal_cannot_recreate_cache(tmp_path, monkeypatch):
    city, cache = configure_server(tmp_path, monkeypatch)

    def fetch(*_args, **_kwargs):
        server.remove_city(city.id)
        return {"latitude": 1, "longitude": 2}

    entry = cached_timeline(city, "imperial", cache, api_key="synthetic", fetch=fetch)
    assert entry.data == {"latitude": 1, "longitude": 2}
    assert cache.get(f"timeline:imperial:{city.id}") is None


def test_expiry_waits_when_settings_migration_is_pending(tmp_path, monkeypatch):
    root = tmp_path / "data"
    settings = tmp_path / "config" / "config.json"
    cache = Cache(root / "cache")
    key = "timeline:imperial:saved-city"
    cache.put(key, {})
    cached_path = cache._path(key)
    old = time.time() - 2 * WEEK_SECONDS
    os.utime(cached_path, (old, old))
    (root / "config.json").write_text("{}")
    monkeypatch.delenv("DWEATHER_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server, "ROOT", root)
    monkeypatch.setattr(server, "CONFIG_PATH", settings)
    monkeypatch.setattr(server, "cache", cache)

    server.expire_cache()
    assert cached_path.is_file()
