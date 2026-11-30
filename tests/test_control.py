import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dweather import control


class ControlTests(unittest.TestCase):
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
