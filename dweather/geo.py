"""First-run IP approximation and provider-based city resolution."""

import math
import re
import threading
import time
from urllib.parse import urlencode

from dweather.city_labels import STATES
from dweather.models import City
from dweather.visual_crossing import fetch_json, timeline

IP_LOCATION_URL = "https://ipapi.co/json/"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/"


def _candidate(data: dict) -> tuple[int, City]:
    identifier = data["id"]
    if type(identifier) is not int or identifier <= 0:
        raise ValueError("Invalid location identifier")
    name = data["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Invalid location name")
    latitude, longitude = float(data["latitude"]), float(data["longitude"])
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise ValueError("Invalid location coordinates")
    parts = []
    for value in (name, data.get("admin2"), data.get("admin1"), data.get("country")):
        if isinstance(value, str) and value.strip() and value.strip().casefold() not in {p.casefold() for p in parts}:
            parts.append(value.strip())
    return identifier, City(", ".join(parts), latitude, longitude)


def search_cities(query: str, *, host_country: str | None = None, fetch=fetch_json) -> list[dict]:
    place, *parts = (part.strip() for part in query.split(","))
    if not place:
        return []
    qualifiers = {part.casefold() for part in parts if part}
    data = fetch(GEOCODING_URL + "search?" + urlencode({"name": place, "count": 100, "language": "en"}))
    results = data.get("results", [])
    if not isinstance(results, list):
        raise ValueError("Unexpected location search response")
    candidates = []
    for item in results:
        try:
            identifier, city = _candidate(item)
        except (TypeError, KeyError, ValueError):
            continue
        country = str(item.get("country") or "").strip().casefold()
        code = str(item.get("country_code") or "").strip().upper()
        is_us = code == "US" or country in {"united states", "united states of america"}
        if qualifiers:
            regions = {str(item.get(f"admin{level}") or "").strip().casefold() for level in range(1, 5)}
            if is_us:
                state = str(item.get("admin1") or "").strip().casefold()
                regions.add(STATES.get(state, "").casefold())
            if not qualifiers <= regions | {country, code.casefold()}:
                continue
        local = bool(host_country) and (code == host_country or (host_country == "US" and is_us))
        candidates.append((not local, {"id": identifier, "name": city.name}))
    return [candidate for _, candidate in sorted(candidates, key=lambda item: item[0])]


def fetch_host_location(url: str) -> dict:
    return fetch_json(url, timeout=3)


def _fetch_host_country(fetch) -> str | None:
    try:
        data = fetch(IP_LOCATION_URL)
        code = data.get("country_code") or data.get("country")
        return code.upper() if isinstance(code, str) and re.fullmatch(r"[A-Za-z]{2}", code) else None
    except (OSError, ValueError, TypeError, RuntimeError):
        return None


_host_country_lock = threading.Lock()
_host_country_value = None
_host_country_expires = 0.0


def host_country() -> str | None:
    """Cache the host's approximate country; retry failures after five minutes."""
    global _host_country_value, _host_country_expires
    with _host_country_lock:
        if time.monotonic() >= _host_country_expires:
            _host_country_value = _fetch_host_country(fetch_host_location)
            _host_country_expires = time.monotonic() + (21600 if _host_country_value else 300)
        return _host_country_value


def city_from_candidate(identifier: int, *, fetch=fetch_json) -> City:
    data = fetch(GEOCODING_URL + "get?" + urlencode({"id": identifier, "language": "en"}))
    actual_id, city = _candidate(data)
    if actual_id != identifier:
        raise ValueError("Location response did not match the selected city")
    return city


def fetch_zip(url: str) -> dict:
    return fetch_json(url, timeout=3)


def guess_city(*, fetch=fetch_json) -> City | None:
    """Ask ipapi.co for an approximate location; callers should handle network failures."""
    data = fetch(IP_LOCATION_URL)
    if data.get("error") or not data.get("city"):
        return None
    try:
        parts = [data.get("city"), data.get("region"), data.get("country_name")]
        return City(", ".join(p for p in parts if p), float(data["latitude"]), float(data["longitude"]))
    except (KeyError, TypeError, ValueError):
        return None


def resolve_city(query: str, *, api_key: str = "", fetch=fetch_json, zip_fetch=fetch_zip) -> City:
    """Resolve one entered location through Visual Crossing; not an autocomplete service."""
    data = timeline(query, api_key=api_key, fetch=fetch, resolve_only=True)
    name = str(data.get("resolvedAddress") or data.get("address") or query)
    match = re.fullmatch(r"\s*(\d{5})(?:-\d{4})?\s*", query)
    if match and re.match(r"^\d{5}(?:-\d{4})?(?:\s*,|\s*$)", name):
        try:
            place = zip_fetch(f"https://api.zippopotam.us/us/{match.group(1)}")["places"][0]
            if place.get("place name") and place.get("state abbreviation"):
                name = f"{place['place name']}, {place['state abbreviation']}"
        except (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError):
            pass
    return City(name, float(data["latitude"]), float(data["longitude"]))
