"""Chrome discovery shared by the Windows browser tests."""

import os
import sys
from pathlib import Path


def chrome_path() -> Path | None:
    """Return the installed Chrome executable, if present."""
    program_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    chrome = program_files / "Google/Chrome/Application/chrome.exe"
    return chrome if chrome.is_file() else None


def browser_server_command() -> list[str]:
    return [sys.executable, "-c", "import runpy; runpy.run_path('tests/browser_server.py', run_name='__main__')"]
