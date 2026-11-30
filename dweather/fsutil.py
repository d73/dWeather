"""Shared atomic writes for dWeather data files."""

import os
import tempfile
from pathlib import Path


def atomic_write(path: Path, text: str) -> os.stat_result:
    """Replace an existing path with UTF-8 text and return the written file's metadata."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = file.name
            file.write(text)
        written = os.stat(temporary)
        os.replace(temporary, path)
        return written
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
