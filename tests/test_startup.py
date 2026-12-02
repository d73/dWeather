import os
import shutil
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen

import pytest

from dweather.startup import startup_args, startup_command


@pytest.mark.integration
class StartupTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows control scripts")
    def test_control_scripts_on_spare_port(self):
        source = Path(__file__).resolve().parent.parent
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        server_log = root / "dweather.log"
        previous_log = b"previous server output\r\n" + b" " * (3 * 1024 * 1024) + b"\r\n"
        server_log.write_bytes(previous_log)
        shutil.copytree(source / "dweather", root / "dweather", ignore=shutil.ignore_patterns("__pycache__"))
        for script in ("start.bat", "stop.bat", "restart.bat"):
            shutil.copy2(source / script, root / script)
        scripts = root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        for executable in ("python.exe", "pythonw.exe"):
            shutil.copy2(source / ".venv" / "Scripts" / executable, scripts / executable)
        shutil.copy2(source / ".venv" / "pyvenv.cfg", root / ".venv" / "pyvenv.cfg")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {
            **os.environ,
            "DWEATHER_DATA_DIR": str(root),
            "DWEATHER_PORT": str(port),
            "VISUAL_CROSSING_API_KEY": "",
            "PYTHONPATH": os.pathsep.join((str(root), str(source / ".venv" / "Lib" / "site-packages"))),
        }

        def run(action):
            return subprocess.run(
                [os.environ["COMSPEC"], "/d", "/c", str(root / f"{action}.bat")],
                cwd=root,
                env=env,
                text=True,
                capture_output=True,
                timeout=35,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

        try:
            for action in ("start", "restart"):
                result = run(action)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                with urlopen(f"http://127.0.0.1:{port}/api/config", timeout=2) as response:
                    self.assertEqual(response.status, 200)
                self.assertTrue((root / "logs" / "dweather.log").read_bytes().startswith(previous_log))
        finally:
            # This token-protected command never kills an unrelated listener.
            stopped = run("stop")
            self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertFalse((root / f".dweather-control-{port}.json").exists())

    @unittest.skipUnless(os.name == "nt", "Windows pythonw startup")
    def test_pythonw_startup_command_serves_requests(self):
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.is_file():
            self.skipTest("pythonw.exe is unavailable")
        with TemporaryDirectory() as directory:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            root = Path(__file__).resolve().parent.parent
            args = startup_args(root)
            self.assertEqual(startup_command(root), subprocess.list2cmdline(args))
            args[-1] = args[-1].replace(
                "from dweather.server import main; main()",
                (
                    "import threading; from dweather import server; "
                    "threading.Timer(4, lambda: os._exit(0)).start(); server.main()"
                ),
            )
            env = {
                **os.environ,
                "DWEATHER_DATA_DIR": directory,
                "DWEATHER_PORT": str(port),
                "VISUAL_CROSSING_API_KEY": "",
            }
            process = subprocess.Popen(args, cwd=root, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 10
                while True:
                    try:
                        with urlopen(f"http://127.0.0.1:{port}/api/config", timeout=1) as response:
                            self.assertEqual(response.status, 200)
                        break
                    except (OSError, URLError):
                        if process.poll() is not None or time.monotonic() >= deadline:
                            self.fail("pythonw server did not start")
                        time.sleep(0.1)
                self.assertTrue((Path(directory) / "logs" / "dweather.log").exists())
            finally:
                # The test-owned child exits itself; the venv launcher then exits too.
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=5)
