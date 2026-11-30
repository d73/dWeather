"""Visual Crossing Timeline client and response normalization."""

import json
import math
import os
import time
from collections.abc import Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from dweather.cache import CacheEntry
from dweather.models import Alert, City, CurrentConditions, DailyItem, HourlyItem, WeatherData
from dweather.usage import LOG

BASE_URL = "https://weather.visualcrossing.com/VisualCrossingWebServices/rest/services/timeline/"


def fetch_json(url: str, *, timeout: float = 15) -> dict:
    request = Request(url, headers={"User-Agent": "dWeather/0.1", "Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise TypeError("Expected a JSON object")
    return result


def timeline(
    location: str, units: str = "imperial", *, api_key: str | None = None, fetch=fetch_json, resolve_only: bool = False
) -> dict:
    if units not in {"imperial", "metric"}:
        raise ValueError("Invalid units")
    if not location.strip():
        raise ValueError("Location is required")
    key = api_key if api_key is not None else os.environ.get("VISUAL_CROSSING_API_KEY")
    if not key:
        raise ValueError("VISUAL_CROSSING_API_KEY is not set")
    params = {
        "unitGroup": "us" if units == "imperial" else "metric",
        "key": key,
        "include": "current,days,hours,alerts",
        "contentType": "json",
    }
    if resolve_only:
        params.update(include="days", elements="datetime")
    location_path = quote(location, safe="") + ("/today" if resolve_only else "")
    # Never log the URL: Visual Crossing authenticates using a query parameter.
    try:
        return fetch(BASE_URL + location_path + "?" + urlencode(params))
    except HTTPError as exc:
        LOG.exception("provider.failed service=VisualCrossing status=%s", exc.code)
        raise RuntimeError(f"Weather service returned HTTP {exc.code}") from None
    except URLError:
        LOG.exception("provider.failed service=VisualCrossing")
        raise RuntimeError("Weather service is unavailable") from None


def cached_timeline(
    city: City,
    units: str,
    cache,
    *,
    force: bool = False,
    api_key: str | None = None,
    fetch=fetch_json,
    ttl_seconds: int | None = None,
):
    """Return cached data or refresh; serve marked-stale data if a refresh fails."""
    if units not in {"imperial", "metric"}:
        raise ValueError("Invalid units")
    location = city.id
    cache_key = f"timeline:{units}:{location}"
    with cache.lock_for(cache_key):
        return _cached_request(location, units, cache, cache_key, force, api_key, fetch, ttl_seconds)


def _cached_request(location, units, cache, cache_key, force, api_key, fetch, ttl_seconds):
    generation = cache.credential_generation
    existing = cache.get(cache_key, ttl_seconds=ttl_seconds)
    if existing and not existing.stale and not force:
        return existing
    failure = cache.failures.get(cache_key)
    if failure and not force and time.monotonic() < failure[0]:
        if existing:
            return CacheEntry(existing.data, existing.updated_at, True, failure[1])
        raise RuntimeError(failure[1])
    try:
        data = timeline(location, units, api_key=api_key, fetch=fetch)
        cache.failures.pop(cache_key, None)
        return cache.put_forecast(location, cache_key, data)
    except (RuntimeError, ValueError, TypeError, OSError) as exc:
        error = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else "Weather service is unavailable"
        delay = 900 if "HTTP 401" in error or "HTTP 403" in error else 60
        if generation == cache.credential_generation:
            cache.failures[cache_key] = (time.monotonic() + delay, error)
        if existing:
            return CacheEntry(existing.data, existing.updated_at, True, error)
        raise


def _optional_number(value, *, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        return None
    return value


def normalize(data: dict) -> WeatherData:
    city = City(
        str(data.get("resolvedAddress") or data.get("address") or ""), float(data["latitude"]), float(data["longitude"])
    )
    days = []
    for day in data.get("days") or []:
        hours = [
            HourlyItem(
                time=f"{day.get('datetime', '')}T{h.get('datetime', '')}",
                epoch=h.get("datetimeEpoch"),
                temperature=h.get("temp"),
                precipitation=h.get("precip"),
                precipitation_probability=h.get("precipprob"),
                icon=h.get("icon"),
            )
            for h in (day.get("hours") or [])
        ]
        days.append(
            DailyItem(
                date=day.get("datetime", ""),
                high=day.get("tempmax"),
                low=day.get("tempmin"),
                precipitation=day.get("precip"),
                precipitation_probability=day.get("precipprob"),
                icon=day.get("icon"),
                sunrise=day.get("sunrise"),
                sunset=day.get("sunset"),
                sunrise_epoch=day.get("sunriseEpoch"),
                sunset_epoch=day.get("sunsetEpoch"),
                moon_phase=_optional_number(day.get("moonphase"), minimum=0, maximum=1),
                hours=hours,
            )
        )
    alerts = [
        Alert(
            event=a.get("event") or "Weather alert",
            headline=a.get("headline"),
            description=a.get("description"),
            onset=a.get("onset"),
            ends=a.get("ends"),
            ends_epoch=a.get("endsEpoch"),
        )
        for a in (data.get("alerts") or [])
    ]
    current = data.get("currentConditions") or {}
    pressure = _optional_number(current.get("pressure"), minimum=1)
    observed_at = _optional_number(current.get("datetimeEpoch"), minimum=0)
    pressure_change = None
    if pressure is not None and observed_at is not None:
        # Only compare actual observations near three hours earlier, never a forecast.
        candidates = []
        for day in data.get("days") or []:
            for hour in day.get("hours") or []:
                timestamp = _optional_number(hour.get("datetimeEpoch"), minimum=0)
                value = _optional_number(hour.get("pressure"), minimum=1)
                if hour.get("source") == "obs" and timestamp is not None and value is not None:
                    age = observed_at - timestamp
                    if 2.5 * 3600 <= age <= 3.5 * 3600:
                        candidates.append((abs(age - 3 * 3600), value))
        if candidates:
            pressure_change = pressure - min(candidates)[1]
    return WeatherData(
        city=city,
        timezone=data.get("timezone"),
        current=CurrentConditions(
            temperature=current.get("temp"),
            feels_like=current.get("feelslike"),
            humidity=current.get("humidity"),
            uv_index=current.get("uvindex"),
            wind_speed=current.get("windspeed"),
            wind_direction=current.get("winddir"),
            pressure=pressure,
            pressure_change_3h=pressure_change,
            dew_point=_optional_number(current.get("dew")),
            cloud_cover=_optional_number(current.get("cloudcover"), minimum=0, maximum=100),
            visibility=current.get("visibility"),
            conditions=current.get("conditions"),
            icon=current.get("icon"),
        ),
        days=days,
        alerts=alerts,
    )


def filter_alerts(alerts: Sequence[Alert], ignored_words: list[str]) -> list[Alert]:
    words = [word.casefold().strip() for word in ignored_words if word.strip()]
    return [
        alert
        for alert in alerts
        if not any(word in " ".join((alert.event, alert.headline or "")).casefold() for word in words)
    ]
