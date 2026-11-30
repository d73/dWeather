from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from dweather.tile_payload import BACKGROUNDS, ICONS, render_tile


def test_each_weather_icon_has_packaged_asset():
    assets = Path(__file__).resolve().parents[1] / "windows_shell" / "package" / "Assets" / "weather"
    assert all((assets / f"{name}.png").is_file() for name in (*ICONS.values(), "unknown"))
    assert all((assets.parent / "weather-compact" / f"{name}.png").is_file()
               for name in (*ICONS.values(), "unknown"))
    backdrops = assets.parent / "backgrounds"
    assert all((backdrops / f"{name}.png").is_file() for name in BACKGROUNDS)


def test_layouts_include_weather_graphics_forecasts_and_accessible_fallbacks():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    data = {
        "city": "Seattle", "updated_at": now.timestamp(), "units": "imperial",
        "current": {"temp": 61, "condition": "Sunny", "icon": "clear-day", "high": 65, "low": 45,
                    "feels_like": 59, "uv_index": 4, "humidity": 70},
        "wind_direction": 315, "wind_speed": 8,
        "days": [{"label": label, "icon": "rain", "high": 65 + n, "low": 45 + n, "precip": 20}
                 for n, label in enumerate(("Mo", "Tu", "We", "Th", "Fr"))],
    }
    root = ET.fromstring(render_tile(data, now=now)[0])
    bindings = {binding.attrib["template"]: binding for binding in root.findall("./visual/binding")}
    assert all(binding.attrib["branding"] == "none" for binding in bindings.values())
    for binding in bindings.values():
        background = binding.find("./image[@placement='background']")
        assert background is not None and background.attrib["hint-overlay"] == "55"
        assert background.attrib["src"].endswith("/backgrounds/clear-day.png")
    for name in ("TileSmall", "TileMedium", "TileWide", "TileLarge"):
        assert bindings[name].find(".//image[@alt='clear day weather']") is not None
        assert "61°" in " ".join(bindings[name].itertext())
    medium = bindings["TileMedium"]
    assert [node.text for node in medium.findall("./text")] == ["Sunny", "↑ 65°  ↓ 45°", "Seattle"]
    assert len(medium.findall("./group/subgroup/text")) == 1
    wide = " ".join(bindings["TileWide"].itertext())
    assert "Seattle" in wide and "Sunny" in wide and "↑65°" not in wide and "Updated" not in wide
    weights = [item.attrib["hint-weight"] for item in bindings["TileWide"].findall("./group[1]/subgroup")]
    assert weights == ["16", "22", "62"]
    for name in ("TileWide", "TileLarge"):
        for image in bindings[name].findall(".//image[@alt='rain weather']"):
            assert "/weather-compact/" in image.attrib["src"] and image.attrib["hint-align"] == "center"
    assert len(bindings["TileWide"].findall(".//image[@alt='rain weather']")) == 3
    assert "Mon" in wide and "Wed" in wide and "Thu" not in wide
    assert "65° / 45°" in wide
    large = " ".join(bindings["TileLarge"].itertext())
    assert "Seattle" in large and "Sunny" in large and "Feels" not in large and "UV" not in large
    assert len(bindings["TileLarge"].findall(".//image[@alt='Low 45°, high 65°']")) == 1
    for image in bindings["TileLarge"].findall(".//image"):
        if "/Assets/ranges/" in image.attrib["src"]:
            assert (Path(__file__).resolve().parents[1] / "windows_shell" / "package" /
                    image.attrib["src"].split("ms-appx:///", 1)[1]).is_file()
    assert len(bindings["TileLarge"].findall(".//image[@alt='rain weather']")) == 5
    no_background = ET.fromstring(render_tile(data, now=now, show_backdrop=False)[0])
    assert not no_background.findall(".//image[@placement='background']")
    data["advisory"] = {"count": 1, "headline": "Wind warning"}
    data["stale"] = True
    alert = ET.fromstring(render_tile(data, now=now)[0])
    assert all(image.attrib["src"].endswith("/backgrounds/alert.png")
               for image in alert.findall(".//image[@placement='background']"))
    assert "⚠ Seattle" in " ".join(alert.itertext()) and "Stale ·" in " ".join(alert.itertext())


def test_long_provider_text_cannot_exceed_payload_limit():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    data = {"city": "<&" * 100000, "updated_at": now.timestamp(),
            "current": {"condition": "<&" * 100000},
            "advisory": {"count": 1, "headline": "<&" * 100000}}
    xml, _ = render_tile(data, now=now)
    assert len(xml.encode("utf-8")) < 65536
    assert all(len(node.text or "") <= 80 for node in ET.fromstring(xml).findall(".//text"))


def test_stale_wide_alert_uses_city_indicator_without_event_text():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    data = {"city": "Seattle", "updated_at": now.timestamp(), "stale": True,
            "current": {"temp": 50}, "advisory": {"count": 1, "headline": "Fallback headline",
                                                        "event": "Flood warning " * 1000}}
    root = ET.fromstring(render_tile(data, now=now)[0])
    wide = root.find("./visual/binding[@template='TileWide']")
    lines = [node.text for node in wide.findall("./group[1]/subgroup/text")]
    assert "⚠ Seattle" in lines and lines[-1].startswith("Stale ·")
    assert "Flood warning" not in " ".join(wide.itertext())
    assert "Fallback headline" not in " ".join(wide.itertext())


def test_four_bindings_escape_weather_and_restrict_assets():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    data = {"city": "A & <B>", "updated_at": now.timestamp(), "units": "metric", "stale": True,
            "current": {"temp": 12.5, "icon": "../../evil", "condition": "Rain & wind", "high": 14, "low": 5},
            "days": [{"label": "Mo", "icon": "rain", "high": 14, "low": 5}],
            "advisory": {"count": 1, "headline": "Wind <warning>"}}
    xml, expiry = render_tile(data, now=now)
    root = ET.fromstring(xml)
    assert all(len(node.text or "") <= 80 for node in root.findall(".//text"))
    assert [node.attrib["template"] for node in root.findall("./visual/binding")] == [
        "TileSmall", "TileMedium", "TileWide", "TileLarge"]
    assert "A &amp; &lt;B&gt;" in xml and "Wind &lt;warning&gt;" not in xml
    assert "../../evil" not in xml and "unknown.png" in xml and "rain.png" in xml
    assert "Stale" in xml and expiry == now + timedelta(hours=6)
    assert "Wind &lt;warning&gt;" not in render_tile(data, now=now, show_alerts=False)[0]


def test_expired_or_invalid_time_rejected():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    for updated in (None, True, float("nan"), (now - timedelta(hours=7)).timestamp(),
                    (now + timedelta(minutes=6)).timestamp()):
        with pytest.raises(ValueError):
            render_tile({"city": "X", "updated_at": updated, "current": {}}, now=now)

