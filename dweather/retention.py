"""Retention periods for dWeather logs and cached forecasts."""

DAY_SECONDS = 24 * 60 * 60
WEEK_SECONDS = 7 * DAY_SECONDS
LOG_ARCHIVE_SECONDS = 30 * DAY_SECONDS
LOG_MAX_BYTES = 10 * 1024 * 1024
