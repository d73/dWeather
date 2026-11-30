"""Start and stop only the dWeather server identified by its private control token."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from dweather.network import lan_addresses
from dweather.paths import PROJECT_ROOT, data_root
from dweather.usage import LOG, configure_usage

ROOT = data_root()
OPENER = build_opener(ProxyHandler({}))


def listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def control_request(port: int, action: str) -> bool:
    try:
        token_path = ROOT / f".dweather-control-{port}.json"
        if not token_path.exists() and not os.environ.get("DWEATHER_DATA_DIR"):
            token_path = PROJECT_ROOT / token_path.name  # Recognize a legacy running instance during migration.
        saved = json.loads(token_path.read_text(encoding="utf-8"))
        token = saved["token"]
        if not isinstance(token, str) or not token:
            return False
        request = Request(
            f"http://127.0.0.1:{port}/api/control/{action}",
            headers={"X-dWeather-Control": token},
            method="POST" if action == "stop" else "GET",
        )
        with OPENER.open(request, timeout=2) as response:
            result = json.load(response)
        return (
            result.get("ok") is True
            if action == "stop"
            else (result.get("service") == "dWeather" and result.get("managed") is True)
        )
    except (OSError, ValueError, KeyError, TypeError, HTTPError, URLError):
        return False


def start(port: int) -> None:
    if listening(port):
        if control_request(port, "status"):
            print("dWeather is already running.")
            print_addresses(port)
            return
        raise RuntimeError(f"Port {port} is in use by an unrecognized service; no process was stopped.")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if os.name != "nt" or not pythonw.is_file():
        raise RuntimeError("A Windows project environment with pythonw.exe is required.")
    flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    child_env = {**os.environ, "DWEATHER_PORT": str(port), "DWEATHER_BACKGROUND": "1"}
    child_env["DWEATHER_LAUNCH_SOURCE"] = os.environ.get("DWEATHER_LAUNCH_ACTION", "launcher")
    if os.environ.get("DWEATHER_DATA_DIR"):
        child_env["DWEATHER_DATA_DIR"] = str(ROOT)
    subprocess.Popen(
        [str(pythonw), "-m", "dweather.server"],
        cwd=PROJECT_ROOT,
        env=child_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if control_request(port, "status"):
            print("dWeather started.")
            print_addresses(port)
            return
        time.sleep(0.2)
    raise RuntimeError(f"dWeather did not start; check {ROOT / 'usage.log'} and the selected port.")


def print_addresses(port: int) -> None:
    print(f"Local: http://127.0.0.1:{port}")
    for address in lan_addresses():
        try:
            with OPENER.open(f"http://{address}:{port}/api/health", timeout=1) as response:
                if response.status == 200 and json.load(response).get("ok") is True:
                    print(f"LAN: http://{address}:{port}")
        except (OSError, ValueError, URLError):
            continue


def stop(port: int) -> None:
    if not listening(port):
        print("dWeather is not running on this port.")
        return
    if not control_request(port, "status") or not control_request(port, "stop"):
        raise RuntimeError(f"Port {port} is not a recognized dWeather instance; no process was stopped.")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not listening(port):
            print("dWeather stopped.")
            return
        time.sleep(0.2)
    raise RuntimeError("dWeather did not stop in time; no other process was terminated.")


def main() -> int:
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in {"start", "stop"}:
            raise ValueError("Use start or stop")
        port = int(os.environ.get("DWEATHER_PORT", "8766"))
        if not 1 <= port <= 65535:
            raise ValueError("DWEATHER_PORT must be between 1 and 65535")
        configure_usage(ROOT)
        action = sys.argv[1]
        operation = os.environ.get("DWEATHER_LAUNCH_ACTION", action)
        LOG.info("launcher.request operation=%s step=%s port=%s project=%s", operation, action, port, PROJECT_ROOT)
        (start if action == "start" else stop)(port)
        LOG.info("launcher.complete operation=%s step=%s port=%s", operation, action, port)
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        LOG.exception("launcher.failed project=%s data=%s", PROJECT_ROOT, ROOT)
        print(f"{exc} Check the launcher settings and retry. (E_LAUNCH)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
