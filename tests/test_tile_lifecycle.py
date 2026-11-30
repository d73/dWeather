import os
import subprocess
from pathlib import Path

import pytest

from dweather.tile_lifecycle import launch_tile_action


@pytest.mark.skipif(os.name != "nt", reason="Windows companion launch")
def test_only_primary_update_launches_without_provider_key(monkeypatch):
    from dweather import tile_lifecycle

    alias = Path("dweather-tile.exe")
    calls = []
    monkeypatch.setattr(tile_lifecycle, "companion_alias", lambda: alias)
    def run(*args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args[0], 0)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("VISUAL_CROSSING_API_KEY", "test-secret")
    assert not launch_tile_action("pin", 9123)
    assert not launch_tile_action("primary", 0)
    assert launch_tile_action("primary", 9123)
    assert calls[0][0][0] == [str(alias), "--primary-refresh"]
    assert calls[0][1]["env"]["DWEATHER_PORT"] == "9123"
    assert "VISUAL_CROSSING_API_KEY" not in calls[0][1]["env"]
    assert calls[0][1]["creationflags"] & subprocess.CREATE_NO_WINDOW
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1))
    assert not launch_tile_action("primary", 9123)
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 15)
    monkeypatch.setattr(subprocess, "run", timeout)
    assert not launch_tile_action("primary", 9123)
