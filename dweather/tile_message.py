"""Build a bounded tile update message from cache-only weather data."""
import json
from datetime import datetime

from dweather.tile_payload import render_tile

MAX_MESSAGE_BYTES = 65536


def build_message(data: dict, *, now: datetime | None = None, show_alerts: bool = True,
                  show_backdrop: bool = True) -> bytes:
    xml, expiry = render_tile(data, now=now, show_alerts=show_alerts, show_backdrop=show_backdrop)
    message = json.dumps({"type": "update", "xml": xml, "expires": expiry.isoformat()}, ensure_ascii=False)
    encoded = message.encode("utf-8")
    if len(encoded) > MAX_MESSAGE_BYTES:
        raise ValueError("Tile update is too large")
    return encoded + b"\n"

