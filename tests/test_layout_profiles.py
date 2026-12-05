"""Exercise file discovery, validation, and the bootstrap contract."""

import json
from copy import deepcopy
from pathlib import Path

from dweather.layout_profiles import discover_profiles, discover_project_profiles, read_profile

DEFAULT = Path(__file__).resolve().parents[1] / "config" / "layouts" / "default.json"


def test_project_discovery_returns_valid_profiles_in_filename_order(tmp_path, caplog):
    directory = tmp_path / "config" / "layouts"
    directory.mkdir(parents=True)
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
    assert discover_project_profiles(tmp_path) == [first, sample, presentation, nested]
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


def test_personal_profile_shadows_shipped_basename_before_validation(tmp_path, caplog):
    shipped = tmp_path / "config" / "layouts"
    personal = shipped / "personal"
    shipped.mkdir(parents=True)
    (shipped / "default.json").write_bytes(DEFAULT.read_bytes())
    original = read_profile(DEFAULT)
    assert discover_project_profiles(tmp_path) == [original]

    personal.mkdir()
    override = deepcopy(original)
    override["display"]["fit_window"] = True
    (personal / "Default.json").write_text(json.dumps(override), encoding="utf-8")
    alternate = {**original, "profile": "derek"}
    (personal / "derek.json").write_text(json.dumps(alternate), encoding="utf-8")
    (shipped / "zed.json").write_text(json.dumps({**original, "profile": "derek"}), encoding="utf-8")
    assert discover_project_profiles(tmp_path) == [override, alternate]
    assert "duplicate layout 'derek' in zed.json; using derek.json" in caplog.text

    (personal / "Default.json").write_text("{broken", encoding="utf-8")
    assert discover_project_profiles(tmp_path) == [alternate]
    assert "Ignoring layout Default.json" in caplog.text
