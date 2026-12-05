import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch

from dweather import control


class ControlTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows managed child")
    def test_start_drops_inherited_provider_key_from_hidden_child(self):
        with (
            patch.dict(os.environ, {"VISUAL_CROSSING_API_KEY": "synthetic-inherited"}),
            patch.object(Path, "is_file", return_value=True),
            patch.object(control, "listening", return_value=False),
            patch.object(control, "control_request", return_value=True),
            patch.object(control, "print_addresses"),
            patch.object(control.subprocess, "Popen") as popen,
        ):
            control.start(8767)
            child = popen.call_args.kwargs
            self.assertNotIn("VISUAL_CROSSING_API_KEY", child["env"])
            self.assertEqual(child["env"]["DWEATHER_PORT"], "8767")
            self.assertTrue(child["creationflags"] & control.subprocess.CREATE_NO_WINDOW)
            self.assertEqual(os.environ["VISUAL_CROSSING_API_KEY"], "synthetic-inherited")

    def test_lan_probes_overlap_with_bounded_workers_and_preserve_order(self):
        addresses = [f"10.0.0.{index}" for index in range(1, 7)]
        first_batch = Barrier(4, timeout=5)
        second_finished = Event()

        def probe(url, *, timeout):
            self.assertEqual(timeout, 1)
            self.assertTrue(url.endswith(":8766/api/health"))
            index = int(url.split(".")[-1].split(":")[0])
            if index <= 4:
                first_batch.wait()
            if index == 1:
                self.assertTrue(second_finished.wait(5))
            if index == 4:
                raise TimeoutError
            response = io.BytesIO(b'{"ok":true}' if index != 6 else b'{"ok":false}')
            response.status = 200
            if index == 2:
                second_finished.set()
            return response

        output = io.StringIO()
        with (
            patch.object(control, "lan_addresses", return_value=addresses),
            patch.object(control.OPENER, "open", side_effect=probe),
            patch.object(control, "ThreadPoolExecutor", wraps=control.ThreadPoolExecutor) as pool,
            patch("sys.stdout", output),
        ):
            control.print_addresses(8766)
        pool.assert_called_once_with(max_workers=4)
        self.assertEqual(output.getvalue().splitlines(), [
            "Local: http://127.0.0.1:8766",
            *(f"LAN: http://{address}:8766" for address in addresses[:3] + addresses[4:5]),
        ])

    def test_legacy_control_file_is_used_only_without_data_override(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / ".dweather-control-8766.json").write_text(json.dumps({"token": "test"}))
            data = project / "data"
            response = io.BytesIO(b'{"service":"dWeather","managed":true}')
            with (
                patch.object(control, "PROJECT_ROOT", project),
                patch.object(control, "ROOT", data),
                patch.dict(os.environ, {}, clear=True),
                patch.object(control.OPENER, "open", return_value=response),
            ):
                self.assertTrue(control.control_request(8766, "status"))
            with (
                patch.object(control, "PROJECT_ROOT", project),
                patch.object(control, "ROOT", data),
                patch.dict(os.environ, {"DWEATHER_DATA_DIR": str(data)}, clear=True),
            ):
                self.assertFalse(control.control_request(8766, "status"))

    def test_unrecognized_listener_is_never_stopped_or_replaced(self):
        with (
            patch.object(control, "listening", return_value=True),
            patch.object(control, "control_request", return_value=False),
            patch.object(control.subprocess, "Popen") as popen,
        ):
            with self.assertRaisesRegex(RuntimeError, "unrecognized"):
                control.start(8766)
            with self.assertRaisesRegex(RuntimeError, "not a recognized"):
                control.stop(8766)
            popen.assert_not_called()

    def test_existing_managed_server_is_not_started_twice(self):
        with (
            patch.object(control, "listening", return_value=True),
            patch.object(control, "control_request", return_value=True),
            patch.object(control.subprocess, "Popen") as popen,
        ):
            control.start(8766)
            popen.assert_not_called()
