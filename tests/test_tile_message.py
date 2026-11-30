import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from dweather.tile_message import build_message


def test_message_contains_rendered_weather_and_expiry():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    message = build_message({"city": "A & B", "updated_at": now.timestamp(),
                             "current": {"temp": 12, "condition": "Sunny"}}, now=now)
    assert message.endswith(b"\n")
    data = json.loads(message)
    assert data["type"] == "update"
    assert "A &amp; B" in data["xml"]
    assert datetime.fromisoformat(data["expires"]) == now + timedelta(hours=6)


def test_rejects_oversized_content():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with (patch("dweather.tile_message.render_tile", return_value=("x" * 70000, now + timedelta(hours=1))),
          pytest.raises(ValueError)):
        build_message({}, now=now)

