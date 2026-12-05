import os
import subprocess
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from windows_shell import tile_transport


def test_missing_prototype_is_a_nonfatal_failure():
    with patch.object(tile_transport.os, "name", "posix"):
        assert tile_transport.send_update({}) is False


@pytest.mark.skipif(os.name != "nt", reason="Windows named pipe transport")
def test_weather_payload_is_sent_as_input_without_visible_window():
    payload = b'{"city":"test"}\n'
    with (patch.object(tile_transport, "build_message", return_value=payload),
          patch.dict(os.environ, {"VISUAL_CROSSING_API_KEY": "synthetic-inherited"}),
          patch.object(tile_transport.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run):
        assert tile_transport.send_update({}) is True
    assert run.call_args.kwargs["input"] == payload
    assert "VISUAL_CROSSING_API_KEY" not in run.call_args.kwargs["env"]
    assert run.call_args.kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW
    assert "test" not in run.call_args.args[0][-1]


@pytest.mark.skipif(os.name != "nt", reason="Windows named pipe transport")
def test_real_local_pipe_accepts_cached_payload():
    name = "dweather-test-" + uuid.uuid4().hex
    script = r"""
$pipe = [System.IO.Pipes.NamedPipeServerStream]::new($env:DWEATHER_TEST_PIPE, [System.IO.Pipes.PipeDirection]::InOut)
try {
  $pipe.WaitForConnection()
  $reader = [System.IO.StreamReader]::new($pipe, [System.Text.Encoding]::UTF8, $false, 1024, $true)
  $writer = [System.IO.StreamWriter]::new($pipe, [System.Text.UTF8Encoding]::new($false), 1024, $true)
  $writer.AutoFlush = $true
  $data = $reader.ReadLine() | ConvertFrom-Json
  if ($data.type -ne 'update' -or $data.xml -notlike '*Seattle*') { exit 2 }
  $writer.WriteLine('ok')
} finally { $pipe.Dispose() }
"""
    executable = os.path.join(os.environ["SYSTEMROOT"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    process = subprocess.Popen(
        [executable, "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "DWEATHER_TEST_PIPE": name},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        with patch.object(tile_transport, "_PIPE_CLIENT", tile_transport._PIPE_CLIENT.replace(
            "dweather-tile-v1", name
        )):
            data = {"city": "Seattle", "updated_at": datetime.now(UTC).timestamp(), "current": {"temp": 61}}
            deadline = time.monotonic() + 5
            while not tile_transport.send_update(data):
                if process.poll() is not None or time.monotonic() >= deadline:
                    pytest.fail("Pipe server did not accept the test update")
            assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
