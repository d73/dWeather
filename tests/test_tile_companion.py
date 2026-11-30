"""Validation checks for a previously built Windows tile companion."""
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dweather.tile_message import build_message

EXE = (Path(__file__).resolve().parents[1] / "windows_shell/companion/bin/Debug"
       / "net8.0-windows10.0.19041.0/dWeather.Tile.exe")


@pytest.mark.skipif(os.name != "nt" or not EXE.is_file(), reason="Build the Windows companion first")
def test_companion_rejects_unsafe_and_expired_updates():
    def validate(xml, expiry):
        message = json.dumps({"type": "update", "expires": expiry.isoformat(), "xml": xml}).encode()
        return subprocess.run([str(EXE), "--validate"], input=message, capture_output=True, timeout=10,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode

    now = datetime.now(UTC)
    valid = '<tile><visual><binding template="TileMedium" branding="none"><text>Sunny</text></binding></visual></tile>'
    remote = '<tile><visual><binding template="TileMedium"><image src="https://example.com/a.png"/></binding></visual></tile>'
    dtd = '<!DOCTYPE tile [<!ENTITY x "x">]><tile><visual/></tile>'
    invalid_background = ('<tile><visual><binding template="TileMedium">'
                          '<image src="ms-appx:///Assets/backgrounds/other.png"/></binding></visual></tile>')
    invalid_overlay = ('<tile><visual><binding template="TileMedium">'
                       '<image placement="background" hint-overlay="99" '
                       'src="ms-appx:///Assets/backgrounds/rain.png"/></binding></visual></tile>')
    range_template = ('<tile><visual><binding template="TileLarge">'
                      '<image src="ms-appx:///Assets/ranges/{}.png"/></binding></visual></tile>')
    assert validate(valid, now + timedelta(minutes=10)) == 0
    assert validate(valid, now - timedelta(minutes=1)) != 0
    assert validate(remote, now + timedelta(minutes=10)) != 0
    assert validate(dtd, now + timedelta(minutes=10)) != 0
    assert validate(invalid_background, now + timedelta(minutes=10)) != 0
    assert validate(invalid_overlay, now + timedelta(minutes=10)) != 0
    assert validate(range_template.format("range-0-6"), now + timedelta(minutes=10)) == 0
    compact = ('<tile><visual><binding template="TileWide">'
               '<image hint-align="center" src="ms-appx:///Assets/weather-compact/{}.png"/>'
               '</binding></visual></tile>')
    assert validate(compact.format("rain"), now + timedelta(minutes=10)) == 0
    assert validate(compact.format("unknown-file"), now + timedelta(minutes=10)) != 0
    assert validate(compact.format("../weather/rain"), now + timedelta(minutes=10)) != 0
    for invalid_range in ("range-5-5", "range-0-7", "range-1-0", "../range-0-6"):
        assert validate(range_template.format(invalid_range), now + timedelta(minutes=10)) != 0

    weather = {"city": "Seattle", "updated_at": now.timestamp(), "units": "imperial",
               "current": {"temp": 61, "condition": "Sunny", "icon": "clear-day"},
               "days": [{"label": day, "icon": "rain", "high": 65 + n, "low": 45 + n}
                        for n, day in enumerate(("Mo", "Tu", "We", "Th", "Fr"))]}
    result = subprocess.run([str(EXE), "--validate"], input=build_message(weather, now=now), capture_output=True,
                            timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode == 0

