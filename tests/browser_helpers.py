"""Chrome discovery shared by the Windows browser tests."""

import os
from pathlib import Path


def chrome_path() -> Path | None:
    """Return the installed Chrome executable, if present."""
    program_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    chrome = program_files / "Google/Chrome/Application/chrome.exe"
    return chrome if chrome.is_file() else None
