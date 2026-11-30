"""Locate app data and copy existing user files into the portable data directory."""

import os
import shutil
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def data_root() -> Path:
    override = os.environ.get("DWEATHER_DATA_DIR")
    return Path(override).expanduser().resolve() if override else PROJECT_ROOT / "data"


def prepare_data(root: Path) -> None:
    """Copy legacy data once, never overwriting the destination or deleting originals."""
    root.mkdir(parents=True, exist_ok=True)
    if os.environ.get("DWEATHER_DATA_DIR") or root != PROJECT_ROOT / "data":
        return
    marker = root / ".legacy-imported"
    if marker.exists():
        return
    names = (".env", "config.json", "dismissals.json", "alert-state.json", "dweather.log")
    files = [PROJECT_ROOT / name for name in names]
    for pattern in ("config.json.bad*", "config.json.premigration*", "alert-state.json.bad*"):
        files.extend(PROJECT_ROOT.glob(pattern))
    for source in files:
        target = root / source.name
        if source.is_file() and not target.exists():
            shutil.copy2(source, target)
    source_cache, target_cache = PROJECT_ROOT / "cache", root / "cache"
    if source_cache.is_dir():
        target_cache.mkdir(exist_ok=True)
        for source in source_cache.iterdir():
            target = target_cache / source.name
            if source.is_file() and not target.exists():
                shutil.copy2(source, target)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as file:
            temporary = file.name
            file.write("1\n")
        os.replace(temporary, marker)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
