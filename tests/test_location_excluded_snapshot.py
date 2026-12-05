"""Rehearse the location-excluded archive and restore with synthetic inputs."""

import json
import os
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from dweather.config import load_config
from dweather.layout_profiles import discover_profiles, discover_project_profiles, read_profile
from scripts.dweather_snapshot import LOCATION_FIELDS, PREFERENCES, rehearse

SHIPPED = Path(__file__).resolve().parents[1] / "config" / "layouts" / "default.json"


@pytest.fixture
def rehearsal(tmp_path):
    override = tmp_path / "overridden-data-root"
    override.mkdir()
    old_layouts = tmp_path / "legacy-layouts"
    old_layouts.mkdir()
    settings = override / "config.json"
    settings.write_text(json.dumps({
        "version": 1, "units": "metric", "start_on_login": True, "idle_shutdown_minutes": 25,
        "background_refresh": True, "warning_notifications": True, "ignore_warning_words": ["Winter Storm"],
        "cities": [{"name": "Exampleville, Sample Province", "latitude": 11.25, "longitude": -22.5}],
        "home_city": "11.250000,-22.500000", "selected_city": "11.250000,-22.500000",
    }), encoding="utf-8")
    default = old_layouts / "default.json"
    default.write_bytes(SHIPPED.read_bytes().replace(b'"fit_window": false', b'"fit_window": true'))
    alternate = deepcopy(read_profile(default))
    alternate["profile"] = "derek"
    derek = old_layouts / "derek.json"
    derek.write_bytes(b'\xef\xbb\xbf// Personal dashboard\r\n' + json.dumps(alternate, indent=2).encode("utf-8"))
    reviewed = tmp_path / "screened-text.json"
    reviewed.write_text(json.dumps(["// Personal dashboard", "derek", "Winter Storm"]), encoding="utf-8")
    archive_root = tmp_path / "global-config"
    archive_root.mkdir()
    return dict(settings=settings, default_layout=default, derek_layout=derek, reviewed_text=reviewed,
                archive=archive_root / "dweather", restore=tmp_path / "restore")


def test_snapshot_roundtrip(rehearsal, monkeypatch):
    settings, default, derek = (rehearsal[key] for key in ("settings", "default_layout", "derek_layout"))
    inputs = {path: path.read_bytes() for path in (settings, default, derek)}
    monkeypatch.setenv("DWEATHER_DATA_DIR", str(settings.parent))
    (settings.parent / ".env").write_text("VISUAL_CROSSING_API_KEY=", encoding="utf-8")
    rehearse(**rehearsal)
    assert all(path.read_bytes() == content for path, content in inputs.items())
    archive, restore = rehearsal["archive"], rehearsal["restore"]
    archive_files = {path.relative_to(archive): path.read_bytes() for path in archive.rglob("*") if path.is_file()}
    assert set(archive_files) == {
        Path("config/config.json"),
        Path("config/layouts/personal/default.json"),
        Path("config/layouts/personal/derek.json"),
    }
    restored_files = {path.relative_to(restore): path.read_bytes() for path in restore.rglob("*") if path.is_file()}
    assert restored_files == archive_files
    assert archive_files[Path("config/layouts/personal/default.json")] == inputs[default]
    assert archive_files[Path("config/layouts/personal/derek.json")] == inputs[derek]
    archived = json.loads(archive_files[Path("config/config.json")])
    assert archived.keys() == PREFERENCES | LOCATION_FIELDS
    assert {key: archived[key] for key in LOCATION_FIELDS} == {
        "cities": [], "home_city": None, "selected_city": None,
    }
    restored_config = load_config(restore / "config" / "config.json")
    assert restored_config.units == "metric"
    assert restored_config.start_on_login is True
    assert restored_config.idle_shutdown_minutes == 25
    assert restored_config.background_refresh is True
    assert restored_config.warning_notifications is True
    assert restored_config.ignore_warning_words == ["Winter Storm"]
    assert restored_config.cities == []
    (restore / "config" / "layouts" / "default.json").write_bytes(SHIPPED.read_bytes())
    actual = discover_project_profiles(restore)
    assert actual == discover_profiles(default.parent)
    assert [profile["profile"] for profile in actual] == ["default", "derek"]
    assert actual[0]["display"]["fit_window"] is True


@pytest.mark.parametrize("field,value", [
    ("location", "different place"), ("version", True), ("version", 2), ("show_warnings", 1),
    ("refresh_minutes", 14), ("cities", {}), ("home_city", []), ("ignore_warning_words", "Winter Storm"),
])
def test_rejects_invalid_settings_without_outputs(rehearsal, field, value):
    settings = rehearsal["settings"]
    data = json.loads(settings.read_bytes())
    data[field] = value
    settings.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid v1 settings"):
        rehearse(**rehearsal)
    assert not rehearsal["archive"].exists()
    assert not rehearsal["restore"].exists()


@pytest.mark.parametrize("target,text,approved,reason", [
    ("settings", "Sample Province", True, "Possible residual location information"),
    ("default_layout", "// Seattle station", False, "Unreviewed free text"),
    ("default_layout", "// Weather near EＸAMPLEVILLE", True, "Possible residual location information"),
    ("derek_layout", "// Coordinates 11.25, -22.5", True, "Possible residual location information"),
    ("derek_layout", "Neighborhood forecast", False, "Unreviewed free text"),
])
def test_rejects_residual_text_before_archiving(rehearsal, target, text, approved, reason):
    path = rehearsal[target]
    if target == "settings":
        settings = json.loads(path.read_bytes())
        settings["ignore_warning_words"].append(text)
        path.write_text(json.dumps(settings), encoding="utf-8")
    elif text.startswith("//"):
        path.write_bytes(path.read_bytes() + f"\r\n{text}\r\n".encode())
    else:
        path.write_bytes(path.read_bytes().replace(b'"City Selector"', json.dumps(text).encode()))
    if approved:
        review = rehearsal["reviewed_text"]
        review.write_text(json.dumps(json.loads(review.read_bytes()) + [text]), encoding="utf-8")
    with pytest.raises(ValueError, match=reason) as error:
        rehearse(**rehearsal)
    assert text not in str(error.value)
    assert not rehearsal["archive"].exists()
    assert not rehearsal["restore"].exists()


def test_existing_restore_is_preserved(rehearsal):
    live_config = rehearsal["restore"] / "config" / "config.json"
    live_config.parent.mkdir(parents=True)
    live_config.write_bytes(b"existing")
    with pytest.raises(ValueError, match="new directory"):
        rehearse(**rehearsal)
    assert live_config.read_bytes() == b"existing"
    assert not rehearsal["archive"].exists()


@pytest.mark.parametrize("target", ["settings", "restore"])
def test_redirected_path_is_rejected(rehearsal, tmp_path, target):
    path = rehearsal[target]
    backing = path.parent if target == "settings" else tmp_path / "backing"
    backing.mkdir(exist_ok=True)
    redirected = tmp_path / "redirected"
    if os.name == "nt":
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(redirected), str(backing)],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
        assert result.returncode == 0, result.stderr.decode(errors="replace")
    else:
        redirected.symlink_to(backing, target_is_directory=True)
    rehearsal[target] = redirected / path.name
    with pytest.raises(ValueError, match="Redirected snapshot paths"):
        rehearse(**rehearsal)
    assert not rehearsal["archive"].exists()
    assert not (backing / "restore").exists()


@pytest.mark.parametrize("extra", ['"private_coordinate": 12.345,', '"profile": "other",'])
def test_rejects_layout_with_unknown_or_duplicate_properties(rehearsal, extra):
    path = rehearsal["derek_layout"]
    original = path.read_bytes()
    path.write_bytes(original.replace(b"{", ("{" + extra).encode(), 1))
    with pytest.raises(ValueError, match="Invalid layout schema"):
        rehearse(**rehearsal)
    assert not rehearsal["archive"].exists()
    assert not rehearsal["restore"].exists()
