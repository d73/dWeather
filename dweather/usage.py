"""Local diagnostics shared by the server and its short-lived launchers."""

import logging
import os
import re
from datetime import datetime
from urllib.parse import quote, quote_plus

from dweather.paths import logs_root, prepare_usage_log
from dweather.rolling_log import RollingLog

LOG = logging.getLogger("dweather.usage")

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


def configure_usage(root):
    root = root.resolve()
    logs = logs_root(root)
    logger = logging.getLogger("dweather")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler) and isinstance(handler.stream, RollingLog) and (
            handler.stream.path in (logs / "usage.log", root / "usage.log")
        ):
            return handler
    path, previous_path = prepare_usage_log(root)
    handler = logging.StreamHandler(RollingLog(path, archive_dir=logs))
    handler.setFormatter(UsageFormatter(
        "%(asctime)s %(levelname)s pid=%(process)d %(pathname)s:%(lineno)d %(message)s"
    ))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    if previous_path is not None:
        LOG.info("storage.migrated source=%s destination=%s", previous_path, path)
    return handler

