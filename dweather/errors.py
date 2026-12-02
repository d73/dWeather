"""Stable, actionable errors returned by the local HTTP API."""

import logging
from pathlib import Path

from fastapi.responses import JSONResponse

from dweather.paths import config_root, data_root, logs_root

LOG = logging.getLogger("dweather")

CATALOG = {
    "E_HOST": (403, "This address is not allowed.", "Open dWeather using a displayed local or LAN address."),
    "E_ORIGIN": (403, "This request came from another site.", "Reload dWeather and try again."),
    "E_SESSION": (403, "This page is not authorized to make changes.", "Reload dWeather and try again."),
    "E_KEY_MISSING": (404, "No API key is configured.", "Enter and save an API key first."),
    "E_INPUT": (400, "The request or setting is invalid.", "Check the value and try again."),
    "E_CONTROL": (403, "The service control request was not authorized.", "Use the dWeather start or stop script."),
    "E_NOT_FOUND": (
        404,
        "The requested city or cached data is unavailable.",
        "Choose a saved city or refresh the forecast.",
    ),
    "E_CONFLICT": (409, "The app state changed.", "Reload dWeather and try again."),
    "E_CONFIG_NEWER": (
        409,
        "Settings were saved by a newer dWeather version.",
        "Update dWeather or move {config} aside.",
    ),
    "E_CONFIG_CORRUPT": (409, "Settings could not be read.", "Restart dWeather to back up and recover {config}."),
    "E_PROVIDER": (
        502,
        "The weather service could not complete the request.",
        "Check the connection and API key, then retry.",
    ),
    "E_AUTH": (502, "The weather provider rejected the API key.", "Check the API key in Settings, then retry."),
    "E_BACKGROUND": (500, "A background update failed.", "Check the connection, API key and notification settings."),
    "E_BACKGROUND_BUSY": (409, "Another background worker is running.", "Close the other dWeather instance."),
    "E_BACKGROUND_STALE": (
        502, "Weather refresh failed; showing saved weather.",
        "The cause is unknown. dWeather will retry automatically."
    ),
    "E_BACKGROUND_AUTH": (
        502, "Weather service rejected access; showing saved weather.", "Check the API key and provider account."
    ),
    "E_BACKGROUND_KEY_MISSING": (
        502, "No API key is configured; showing saved weather.", "Enter and save an API key in Settings."
    ),
    "E_BACKGROUND_RATE_LIMIT": (
        502, "Weather service rate limit reached; showing saved weather.",
        "Check the provider quota; dWeather will retry automatically."
    ),
    "E_BACKGROUND_UNREACHABLE": (
        502, "Weather service could not be reached; showing saved weather.",
        "Check the connection; dWeather will retry automatically."
    ),
    "E_BACKGROUND_PROVIDER": (
        502, "Weather service returned an error; showing saved weather.", "dWeather will retry automatically."
    ),
    "E_BACKGROUND_START": (
        500,
        "The background worker could not start.",
        "Restart dWeather and check for another instance.",
    ),
    "E_CONNECTION": (503, "dWeather could not be reached.", "Start or restart the service, then reload."),
    "E_RESPONSE": (502, "dWeather returned an unreadable response.", "Reload and try again."),
    "E_LOCATION": (502, "The location could not be determined.", "Search for the city manually."),
    "E_REQUEST": (400, "The request failed.", "Try again."),
    "E_GENERAL": (500, "An unexpected error occurred.", "Reload the page and check {log}."),
    "E_LAUNCH": (500, "The dWeather launcher could not complete the action.", "Check the launcher settings and retry."),
    "E_CACHE": (503, "The saved weather data could not be read.", "Refresh the forecast and try again."),
    "E_STORAGE": (500, "The app could not save its data.", "Check access to {data} and try again."),
}


def error_response(code: str, diagnostic: str = "", *, root: Path | None = None) -> JSONResponse:
    status, detail, action = CATALOG[code]
    action = _format_action(action, root)
    LOG.warning("%s HTTP %s %s", code, status, diagnostic)
    return JSONResponse({"detail": detail, "code": code, "action": action}, status_code=status)


def error_message(code: str, *, root: Path | None = None) -> str:
    _, detail, action = CATALOG[code]
    action = _format_action(action, root)
    LOG.warning("%s", code)
    return f"{detail} {action} ({code})"


def _format_action(action: str, root: Path | None) -> str:
    root = (root or data_root()).resolve()
    return action.format(data=root, config=config_root(root) / "config.json", log=logs_root(root) / "dweather.log")
