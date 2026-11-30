"""Opt-in per-user Windows startup entry."""

import contextlib
import os
import subprocess
import sys
from pathlib import Path

from dweather.usage import LOG

VALUE_NAME = "dWeather"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_args(root: Path) -> list[str]:
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    if not pythonw.is_file():
        raise RuntimeError("pythonw.exe was not found; startup cannot run without a console")
    # The process starts from any directory; explicitly select the project directory.
    code = f"import os; os.chdir({str(root)!r}); from dweather.server import main; main()"
    return [str(pythonw), "-c", code]


def startup_command(root: Path) -> str:
    return subprocess.list2cmdline(startup_args(root))


def set_startup(enabled: bool, root: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("Windows startup is only available on Windows")
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            command = startup_command(root)
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)
            LOG.info(
                "startup.registered registry=HKEY_CURRENT_USER\\%s value=%s command=%s", RUN_KEY, VALUE_NAME, command,
            )
        else:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, VALUE_NAME)
            LOG.info("startup.removed registry=HKEY_CURRENT_USER\\%s value=%s", RUN_KEY, VALUE_NAME)
