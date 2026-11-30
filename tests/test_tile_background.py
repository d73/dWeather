"""Exercise the actual companion HTTP gate without activating a Windows task."""
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

EXE = (Path(__file__).resolve().parents[1] / "windows_shell/companion/bin/Debug"
       / "net8.0-windows10.0.19041.0/dWeather.Tile.exe")
pytestmark = pytest.mark.skipif(os.name != "nt" or not EXE.is_file(), reason="Build the Windows companion first")


@pytest.mark.parametrize("service,enabled,mode,expected,paths", [
    ("dWeather", False, "background", 0, ["/api/background-status"]),
    ("dWeather", True, "background", 2, ["/api/background-status", "/api/tile/rendered"]),
    ("dWeather", False, "manual", 2, ["/api/background-status", "/api/tile/rendered"]),
    ("other", True, "background", 1, ["/api/background-status"]),
])
def test_source_checks_service_and_background_setting(service, enabled, mode, expected, paths):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            body = json.dumps({"service": service, "background_refresh": enabled}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run([str(EXE), "--probe-source", str(http.server_port), mode],
                                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == expected
        assert seen == paths
    finally:
        http.shutdown()
        http.server_close()
        thread.join(timeout=5)


def test_source_does_not_follow_redirects():
    targets = []

    class Target(BaseHTTPRequestHandler):
        def do_GET(self):
            targets.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    target_thread = threading.Thread(target=target.serve_forever, daemon=True)
    target_thread.start()

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}/unexpected")
            self.end_headers()

        def log_message(self, *_args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run([str(EXE), "--probe-source", str(http.server_port), "background"],
                                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 1
        assert not targets
    finally:
        http.shutdown()
        http.server_close()
        thread.join(timeout=5)
        target.shutdown()
        target.server_close()
        target_thread.join(timeout=5)
