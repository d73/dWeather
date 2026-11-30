"""Local diagnostics shared by the server and its short-lived launchers."""

import logging
import os
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler
from urllib.parse import quote, quote_plus

LOG = logging.getLogger("dweather.usage")
MAX_BYTES = 10 * 1024 * 1024


class UsageFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        return datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds")

    def format(self, record):
        message = super().format(record)
        message = re.sub(r"(?i)(https?://[^\s?#'\"]+)\?[^\s'\"]*", r"\1?[redacted]", message)
        key = os.environ.get("VISUAL_CROSSING_API_KEY")
        if key:
            for value in {key, quote(key, safe=""), quote_plus(key)}:
                message = message.replace(value, "[redacted]")
        return message


class UsageHandler(RotatingFileHandler):
    """Close the stream under a cross-process lock so Windows can rotate it."""

    def shouldRollover(self, record):
        size = os.path.getsize(self.baseFilename) if os.path.isfile(self.baseFilename) else 0
        line = (self.format(record) + self.terminator).replace("\n", os.linesep)
        return size > 0 and size + len(line.encode("utf-8")) > self.maxBytes

    def emit(self, record):
        try:
            with open(self.baseFilename + ".lock", "a+b") as lock:
                lock.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    super().emit(record)
                finally:
                    if self.stream is not None:
                        self.stream.close()
                        self.stream = None
        except Exception:
            self.handleError(record)


def configure_usage(root):
    path = root.resolve() / "usage.log"
    logger = logging.getLogger("dweather")
    for handler in logger.handlers:
        if isinstance(handler, UsageHandler) and handler.baseFilename == str(path):
            return handler
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = UsageHandler(path, maxBytes=MAX_BYTES, backupCount=1, encoding="utf-8", delay=True)
    handler.setFormatter(UsageFormatter(
        "%(asctime)s %(levelname)s pid=%(process)d %(pathname)s:%(lineno)d %(message)s"
    ))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return handler

