"""Send cache-derived updates to the optional, current-user-only tile prototype."""
import os
import subprocess
from pathlib import Path

from dweather.paths import child_environment
from dweather.tile_message import build_message

# Fixed script; weather content goes only through stdin, never into a shell command.
_PIPE_CLIENT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
$pipe = [System.IO.Pipes.NamedPipeClientStream]::new(
    '.', 'dweather-tile-v1', [System.IO.Pipes.PipeDirection]::InOut)
try {
    $pipe.Connect(1000)
    $writer = [System.IO.StreamWriter]::new($pipe, [System.Text.UTF8Encoding]::new($false), 1024, $true)
    $writer.AutoFlush = $true
    $reader = [System.IO.StreamReader]::new($pipe, [System.Text.Encoding]::UTF8, $false, 1024, $true)
    $writer.WriteLine([Console]::In.ReadLine())
    if ($reader.ReadLine() -ne 'ok') { exit 2 }
} finally { $pipe.Dispose() }
"""


def send_update(data: dict, *, timeout: float = 4.0) -> bool:
    """Return false when the optional prototype is absent or an update fails."""
    if os.name != "nt":
        return False
    root = os.environ.get("SYSTEMROOT")
    if not root:
        return False
    executable = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        message = build_message(data)
        result = subprocess.run(
            [str(executable), "-NoProfile", "-NonInteractive", "-Command", _PIPE_CLIENT],
            input=message,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=child_environment(),
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
        return result.returncode == 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


