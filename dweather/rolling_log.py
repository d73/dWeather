"""Append and rotate logs without keeping the active file open between writes."""

import contextlib
import io
import os
import time
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from dweather.retention import DAY_SECONDS, LOG_ARCHIVE_SECONDS, LOG_MAX_BYTES, WEEK_SECONDS


class RollingLog(io.TextIOBase):
    encoding = "utf-8"

    def __init__(self, path: Path, *, archive_dir: Path | None = None):
        super().__init__()
        self.path = path
        self.archive_dir = archive_dir if archive_dir is not None else path.parent / "logs"
        self.next_archive_check = 0.0

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if text:
            self._update(text)
        return len(text)

    def maintain(self) -> None:
        with contextlib.suppress(OSError):
            self._update("")

    def _update(self, text: str) -> None:
        # The lock also stores when the current file started, across launcher invocations
        # and server restarts. A separate lock lets Windows rename the closed log.
        with self.path.with_suffix(self.path.suffix + ".lock").open("a+b") as lock:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
            with contextlib.suppress(OSError):
                self._rotate(lock, text, time.time())
            if text:
                with self.path.open("a", encoding=self.encoding) as stream:
                    stream.write(text)

    def _rotate(self, lock, text: str, now: float) -> None:
        try:
            active = self.path.stat()
        except FileNotFoundError:
            active = None

        lock.seek(0)
        try:
            started = float(lock.read())
        except ValueError:
            started = None
        if active is not None and started is None:
            started = min(active.st_mtime, getattr(active, "st_birthtime", active.st_mtime))
            self._set_started(lock, started)

        # Keep writing to the active file if Windows denies the rename. A successful
        # rename leaves a recoverable source even if compression is interrupted.
        if active is not None and active.st_size and (
            active.st_size + len(text.replace("\n", os.linesep).encode(self.encoding)) >= LOG_MAX_BYTES
            or (started is not None and now - started >= WEEK_SECONDS)
        ):
            self.archive_dir.mkdir(exist_ok=True)
            pending = self.archive_dir / f"{self.path.name}.{int(now)}.{uuid4().hex}.pending"
            self.path.rename(pending)
            active = None
            with contextlib.suppress(OSError):
                self._archive(pending)
        if active is None and text:
            self._set_started(lock, now)

        if now >= self.next_archive_check:
            self.next_archive_check = now + DAY_SECONDS
            for pending in self.archive_dir.glob(f"{self.path.name}.*.pending"):
                with contextlib.suppress(OSError):
                    self._archive(pending)
            for archive in self.archive_dir.glob(f"{self.path.name}.*.zip"):
                with contextlib.suppress(OSError):
                    if now - archive.stat().st_mtime >= LOG_ARCHIVE_SECONDS:
                        archive.unlink()

    @staticmethod
    def _set_started(lock, now: float) -> None:
        lock.seek(0)
        lock.truncate()
        lock.write(str(now).encode("ascii"))
        lock.flush()

    def _archive(self, pending: Path) -> None:
        archive = pending.with_suffix(".zip")
        if not archive.exists():
            temporary = archive.with_suffix(".zip.tmp")
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as zipped:
                zipped.write(pending, arcname=self.path.name)
            temporary.replace(archive)
        pending.unlink()
