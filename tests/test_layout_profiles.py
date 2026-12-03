"""Exercise file discovery, validation, and the bootstrap contract."""

import json
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from fastapi.testclient import TestClient

from dweather import server
from dweather.layout_profiles import discover_profiles, read_profile

DEFAULT = Path(__file__).resolve().parents[1] / "layouts" / "default.json"


def test_bootstrap_returns_valid_profiles_in_filename_order(tmp_path, monkeypatch, caplog):
    directory = tmp_path / "layouts"
    directory.mkdir()
    sample = read_profile(DEFAULT)
    first = deepcopy(sample)
    first["profile"] = "Default"
    first["display"]["columns"][0]["title"] = 'Weather // "Home" /* east */'
    duplicate = deepcopy(first)
    duplicate["display"]["columns"][0]["title"] = "Duplicate"
    (directory / "b.json").write_text(json.dumps(duplicate), encoding="utf-8")
    (directory / "A.jsonc").write_text("/* Header */\n" + json.dumps(first)[:-1] + ",\n}", encoding="utf-8")
    (directory / "C.json").write_bytes(DEFAULT.read_bytes())
    (directory / "D.json").write_text("{broken", encoding="utf-8")
    broken = deepcopy(sample)
    broken["display"]["columns"][1]["rows"][2]["breakpoints"][1]["panel_spans"] = {"sun-sky": 2}
    (directory / "E.json").write_text(json.dumps(broken), encoding="utf-8")
    (directory / "F.json").write_text(
        json.dumps({**sample, "profile": "overflow"})[:-1] + ', "extra": 1e500}', encoding="utf-8",
    )
    (directory / "G.json").write_text(json.dumps({**sample, "profile": "oversized integer", "extra": 10**400}),
                                      encoding="utf-8")
    (directory / "H.json").write_text(json.dumps({**sample, "profile": "invalid Unicode", "extra": "\ud800"}),
                                      encoding="utf-8")
    presentation = deepcopy(sample)
    presentation["profile"] = "different presentation"
    presentation["display"]["columns"][1]["rows"][2]["columns"][0]["presentation"] = "chart"
    (directory / "I.json").write_text(json.dumps(presentation), encoding="utf-8")
    nested = deepcopy(sample)
    nested["profile"] = "Title on group"
    nested["display"]["columns"][1]["rows"][2]["title"] = "Outlook Summary"
    (directory / "J.json").write_text(json.dumps(nested), encoding="utf-8")
    duplicate_id = deepcopy(nested)
    duplicate_id["display"]["columns"][1]["rows"][2]["columns"][0]["id"] = "hourly-forecast"
    (directory / "K.json").write_text(json.dumps(duplicate_id), encoding="utf-8")
    wrapped = deepcopy(nested)
    wrapped["display"]["columns"][0] = {"panel": wrapped["display"]["columns"][0]}
    (directory / "L.json").write_text(json.dumps(wrapped), encoding="utf-8")
    (directory / "not-a-profile.txt").write_text(json.dumps(sample), encoding="utf-8")
    (directory / "not-a-file.json").mkdir()
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "CONFIG_PATH", tmp_path / "config.json")
    with closing(TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 12345))) as client:
        response = client.get("/api/bootstrap")
    assert response.status_code == 200
    assert response.json()["layout_profiles"] == [first, sample, presentation, nested]
    assert "duplicate layout 'Default' in b.json; using A.jsonc" in caplog.text
    assert "Ignoring layout D.json" in caplog.text
    for filename in ("E.json", "F.json", "G.json", "H.json", "K.json", "L.json"):
        assert f"Ignoring layout {filename}" in caplog.text


def test_missing_empty_and_unusable_layout_directories(tmp_path):
    directory = tmp_path / "layouts"
    assert discover_profiles(directory) == []
    directory.mkdir()
    assert discover_profiles(directory) == []
    (directory / "bad.jsonc").write_text('{"profile": null}', encoding="utf-8")
    assert discover_profiles(directory) == []
