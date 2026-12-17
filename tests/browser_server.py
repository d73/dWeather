"""Run the disposable browser-test server with no native toast or provider calls."""

import json
import os
import sys
from functools import partial
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType
from urllib.error import URLError

from dweather import notifications, visual_crossing, worker
from dweather.models import Alert, City

TOAST_LOG = "browser-test-toasts.jsonl"


def capture_toasts(root: Path) -> None:
    def send(city: City, alert: Alert) -> None:
        with (root / TOAST_LOG).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"city": city.name, "event": alert.event}) + "\n")

    # Settings still see notification support. If a caller bypasses the fake sender, the
    # native import fails instead of reaching Windows.
    stub = ModuleType("windows_toasts")
    stub.__spec__ = ModuleSpec(stub.__name__, loader=None)
    sys.modules[stub.__name__] = stub
    worker.notify_new = partial(notifications.notify_new, send=send)


def reject_provider_request(*_args, **_kwargs):
    raise URLError("Browser tests use cached weather and intercepted provider responses")


def main() -> None:
    if not os.environ.get("DWEATHER_DATA_DIR"):
        raise RuntimeError("Browser test server requires a disposable data directory")

    from dweather import server

    if os.environ.get("DWEATHER_TEST_BUILTIN_LAYOUT") == "1":
        # The legacy resize handles are intentionally hidden for custom profiles.
        server.discover_project_profiles = lambda _root: []
    capture_toasts(server.ROOT)
    visual_crossing.urlopen = reject_provider_request
    server.launch_tile_action = lambda _action, _port: False
    # Keep the test worker independent of any other dWeather instance on this PC.
    server.Worker = partial(worker.Worker, mutex_name=f"Local\\dWeatherBrowserTest-{os.getpid()}")
    server.main()


if __name__ == "__main__":
    main()
