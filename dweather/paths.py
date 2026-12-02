"""Resolve checkout paths and relocate legacy runtime files."""

import logging
import os
from pathlib import Path

from dweather.fsutil import atomic_write

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG = logging.getLogger("dweather")
MIGRATION_MARKER = ".root-layout-migrated"


def data_root() -> Path:
    override = os.environ.get("DWEATHER_DATA_DIR")
    return Path(override).expanduser().resolve() if override else PROJECT_ROOT / "data"


def configured_port() -> int:
    port = int(os.environ.get("DWEATHER_PORT", "8766"))
    if not 1 <= port <= 65535:
        raise ValueError("DWEATHER_PORT must be between 1 and 65535")
    return port


def _uses_project_layout(root: Path) -> bool:
    return not os.environ.get("DWEATHER_DATA_DIR") and root == PROJECT_ROOT / "data"


def config_root(root: Path) -> Path:
    return PROJECT_ROOT / "config" if _uses_project_layout(root) else root


def logs_root(root: Path) -> Path:
    return root / "logs"


def _move_file(source: Path, target: Path) -> bool:
    if source.is_symlink() or not source.is_file() or target.exists():
        return False
    try:
        if os.name == "nt":
            source.rename(target)
        else:
            # POSIX rename can overwrite the destination. An exclusive link cannot.
            os.link(source, target)
            source.unlink()
    except (FileExistsError, FileNotFoundError):
        return False
    return True


def prepare_usage_log(root: Path) -> tuple[Path, Path | None]:
    target = logs_root(root) / "usage.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    source = root / target.name
    moved = source if not (root / MIGRATION_MARKER).exists() and _move_file(source, target) else None
    return target, moved


def _relocate(source: Path, target: Path) -> None:
    if _move_file(source, target):
        LOG.info("storage.migrated source=%s destination=%s", source, target)


def _relocate_cache(source: Path, target: Path) -> None:
    if source.is_symlink() or not source.is_dir() or target.exists():
        return
    if os.name == "nt":
        try:
            source.rename(target)
        except FileExistsError:
            return
        LOG.info("storage.migrated source=%s destination=%s", source, target)
    else:
        # Reserve the destination without replacing any existing directory.
        try:
            target.mkdir()
        except FileExistsError:
            return
        for entry in source.iterdir():
            _relocate(entry, target / entry.name)


def prepare_data(root: Path) -> None:
    """Migrate checkout data once and keep all destination files on conflict."""
    logs = logs_root(root)
    config = config_root(root)
    for directory in (logs, config):
        directory.mkdir(parents=True, exist_ok=True)

    marker = root / MIGRATION_MARKER
    if marker.exists():
        return

    _relocate(root / "dweather.log", logs / "dweather.log")
    if _uses_project_layout(root):
        _relocate(PROJECT_ROOT / "dweather.log", logs / "dweather.log")
        for source_dir in (root, PROJECT_ROOT):
            for name in (".env", "config.json"):
                _relocate(source_dir / name, config / name)
            for pattern in ("config.json.bad*", "config.json.premigration*"):
                for source in source_dir.glob(pattern):
                    _relocate(source, config / source.name)
        if not (root / ".legacy-imported").exists():
            for name in ("dismissals.json", "alert-state.json"):
                _relocate(PROJECT_ROOT / name, root / name)
            for source in PROJECT_ROOT.glob("alert-state.json.bad*"):
                _relocate(source, root / source.name)
        _relocate_cache(PROJECT_ROOT / "cache", root / "cache")

    atomic_write(marker, "1\n")
