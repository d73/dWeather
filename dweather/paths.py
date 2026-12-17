"""Resolve checkout paths and relocate legacy runtime files."""

import logging
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from itertools import count
from pathlib import Path

from dweather.fsutil import atomic_write, file_stamp

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG = logging.getLogger("dweather")
MIGRATION_MARKER = ".root-layout-migrated"
PROVIDER_KEY_NAME = "VISUAL_CROSSING_API_KEY"
_CREDENTIAL_MIGRATION_MARKER = ".credential-migrated"


def data_root() -> Path:
    override = os.environ.get("DWEATHER_DATA_DIR")
    # Keep the chosen path intact so credential checks can detect redirected directories.
    return Path(os.path.abspath(Path(override).expanduser())) if override else PROJECT_ROOT / "data"


def configured_port() -> int:
    port = int(os.environ.get("DWEATHER_PORT", "8766"))
    if not 1 <= port <= 65535:
        raise ValueError("DWEATHER_PORT must be between 1 and 65535")
    return port


def _uses_project_layout(root: Path) -> bool:
    return not os.environ.get("DWEATHER_DATA_DIR") and root == PROJECT_ROOT / "data"


def config_root(root: Path) -> Path:
    return PROJECT_ROOT / "config" if _uses_project_layout(root) else root


def credential_path(root: Path) -> Path:
    return config_root(root) / "secrets" / ".env"


def child_environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name.upper() != PROVIDER_KEY_NAME}


def credential_stamp(path: Path):
    """Inspect a credential file without accepting links or Windows reparse points."""
    for candidate in (*reversed(path.parents), path):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("Credential paths cannot use filesystem indirection")
        if candidate == path:
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("Credential path must be a regular file with one link")
            return file_stamp(info)
        if not stat.S_ISDIR(info.st_mode):
            raise OSError("Credential parent must be a directory")


@contextmanager
def credential_write_lock(path: Path):
    """Coordinate startup migration and key saves across dWeather instances."""
    lock_path = path.with_name(".credentials.lock")
    credential_stamp(lock_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    credential_stamp(lock_path)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(lock_path, flags, 0o600), "r+b") as lock:
        credential_stamp(lock_path)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def legacy_credential_paths(root: Path) -> tuple[Path, ...]:
    if _uses_project_layout(root):
        return config_root(root) / ".env", root / ".env", PROJECT_ROOT / ".env"
    return (root / ".env",)


def prepare_credentials(root: Path) -> None:
    """Move a legacy key independently of the older root-layout migration."""
    target = credential_path(root)
    legacy = legacy_credential_paths(root)
    try:
        if not any(credential_stamp(path) is not None for path in legacy):
            return
        with credential_write_lock(target):
            stamps = {path: credential_stamp(path) for path in (target, *legacy)}
            marker = target.with_name(_CREDENTIAL_MIGRATION_MARKER)
            migrated = credential_stamp(marker) is not None
            existing = [path for path, stamp in stamps.items() if stamp is not None]
            if not existing:
                return
            first, *rest = existing
            if any(not _same_contents(first, other) for other in rest):
                LOG.warning("storage.credentials_conflict paths=%s", ", ".join(map(str, existing)))
                return
            if any(credential_stamp(path) != stamp for path, stamp in stamps.items()):
                raise OSError("Credential file changed during migration")
            if first != target:
                if migrated:
                    LOG.warning("storage.credentials_legacy_after_migration path=%s", target)
                    return
                stamp = stamps[first]
                if stamp is None or not _publish_legacy_credential(first, target, stamp):
                    raise OSError("Credential destination changed during migration")
                LOG.info("storage.migrated source=%s destination=%s", first, target)
            if not migrated:
                atomic_write(marker, "1\n")
            if rest:
                LOG.info("storage.credentials_duplicate paths=%s", ", ".join(map(str, rest)))
    except OSError:
        LOG.warning("storage.credentials_migration_deferred path=%s", target)


def _publish_legacy_credential(source: Path, target: Path, stamp: tuple[int, ...]) -> bool:
    if os.name == "nt":
        return _move_file(source, target)
    # Publish a private copy so permissive legacy file modes are not carried forward.
    descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=".credentials-")
    pending = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as staged, source.open("rb") as original:
            if file_stamp(os.fstat(original.fileno())) != stamp:
                return False
            shutil.copyfileobj(original, staged)
            staged.flush()
            os.fsync(staged.fileno())
        if credential_stamp(source) != stamp:
            return False
        os.link(pending, target)
    finally:
        pending.unlink(missing_ok=True)
    if credential_stamp(source) == stamp:
        source.unlink()
    return True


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
    if not (root / MIGRATION_MARKER).exists():
        try:
            if _move_file(source, target):
                return target, source
        except OSError:
            LOG.warning("storage.migration_deferred source=%s destination=%s", source, target)
            # Keep using the old log for this process so startup cannot create a
            # destination that blocks the next attempt.
            return source, None
    return target, None


def _relocate(source: Path, target: Path) -> bool:
    try:
        if _move_file(source, target):
            LOG.info("storage.migrated source=%s destination=%s", source, target)
    except OSError:
        LOG.warning("storage.migration_deferred source=%s destination=%s", source, target)
        return False
    return True


def _same_contents(source: Path, target: Path) -> bool:
    before = [file_stamp(path.stat()) for path in (source, target)]
    with source.open("rb") as old, target.open("rb") as current:
        while True:
            chunk = old.read(64 * 1024)
            if chunk != current.read(64 * 1024):
                return False
            if not chunk:
                break
    if before != [file_stamp(path.stat()) for path in (source, target)]:
        raise OSError("Migration source or destination changed during comparison")
    return True


def _relocate_or_archive(source: Path, target: Path, archive: Path) -> bool:
    try:
        if _move_file(source, target):
            LOG.info("storage.migrated source=%s destination=%s", source, target)
        elif not source.is_symlink() and source.is_file() and target.is_file() and not target.is_symlink():
            if _same_contents(source, target):
                source.unlink()
                LOG.info("storage.removed_duplicate source=%s matching=%s", source, target)
            else:
                if archive.is_symlink() or archive.is_junction():
                    raise OSError("The legacy archive must be a local directory")
                archive.mkdir(exist_ok=True)
                for index in count():
                    backup = archive / (f"{source.name}.{index}" if index else source.name)
                    if _move_file(source, backup):
                        LOG.info("storage.migrated source=%s destination=%s", source, backup)
                        break
                    if not source.is_file():
                        break
                    if not backup.exists() and not backup.is_symlink():
                        raise OSError("Legacy file could not be moved into the archive")
        return True
    except OSError:
        LOG.warning("storage.migration_deferred source=%s destination=%s", source, target)
        return False


def _relocate_cache(source: Path, target: Path) -> bool:
    try:
        if source.is_symlink() or not source.is_dir():
            return True
        if os.name == "nt":
            if not target.exists():
                source.rename(target)
                LOG.info("storage.migrated source=%s destination=%s", source, target)
        else:
            # Resume partially moved files only for a directory this migration created.
            pending = target / ".legacy-cache-move"
            if not target.exists():
                target.mkdir()
                pending.touch(exist_ok=False)
            elif not pending.is_file():
                return True
            results = [_relocate(entry, target / entry.name) for entry in source.iterdir()]
            if not all(results):
                return False
            pending.unlink(missing_ok=True)
    except (FileExistsError, FileNotFoundError):
        return True
    except OSError:
        LOG.warning("storage.migration_deferred source=%s destination=%s", source, target)
        return False
    return True


def settings_migration_pending(root: Path, settings: Path) -> bool:
    """A temporarily missing new config must not make existing caches unowned."""
    return (
        _uses_project_layout(root)
        and not (root / MIGRATION_MARKER).exists()
        and not settings.exists()
        and any((directory / settings.name).is_file() for directory in (root, PROJECT_ROOT))
    )


def prepare_data(root: Path) -> None:
    """Migrate checkout data once, retrying blocked moves on the next start."""
    logs = logs_root(root)
    config = config_root(root)
    for directory in (logs, config):
        directory.mkdir(parents=True, exist_ok=True)

    prepare_credentials(root)
    marker = root / MIGRATION_MARKER
    if marker.exists():
        return

    # The usage handler tries its move before it opens either log.
    results = [not (root / "usage.log").is_file() or (logs / "usage.log").exists()]
    paths = {"dweather.log": logs / "dweather.log"}
    use_project_layout = _uses_project_layout(root)
    if use_project_layout:
        paths["config.json"] = config / "config.json"
        for directory in (root, PROJECT_ROOT):
            for pattern in ("config.json.bad*", "config.json.premigration*"):
                paths.update({item.name: config / item.name for item in directory.glob(pattern)})
        if not (root / ".legacy-imported").exists():
            for name in ("dismissals.json", "alert-state.json"):
                results.append(_relocate(PROJECT_ROOT / name, root / name))
            for source in PROJECT_ROOT.glob("alert-state.json.bad*"):
                results.append(_relocate(source, root / source.name))
        results.append(_relocate_cache(PROJECT_ROOT / "cache", root / "cache"))

    for name, target in paths.items():
        if name == "dweather.log":
            # The running server may have created a new log after a failed move.
            moved = _relocate_or_archive(root / name, target, logs / "legacy")
        else:
            moved = _relocate(root / name, target)
        if moved and use_project_layout:
            moved = _relocate_or_archive(PROJECT_ROOT / name, target, root / "legacy-root")
        results.append(moved)

    if all(results):
        try:
            atomic_write(marker, "1\n")
        except OSError:
            LOG.warning("storage.migration_marker_deferred path=%s", marker)
