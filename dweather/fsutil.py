"""Shared atomic writes for dWeather data files."""

import os
import tempfile
from pathlib import Path


def file_identity(stat: os.stat_result) -> tuple[int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def file_stamp(stat: os.stat_result) -> tuple[int, int, int, int, int]:
    return (*file_identity(stat), stat.st_ctime_ns)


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
