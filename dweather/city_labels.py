"""Collision-aware saved-city names for compact tile display."""

from collections import Counter

# Standard state abbreviations corresponding to the web city's display formatter.
STATES = dict(
    zip(
        [
            "alabama",
            "alaska",
            "arizona",
            "arkansas",
            "california",
            "colorado",
            "connecticut",
            "delaware",
            "district of columbia",
            "florida",
            "georgia",
            "hawaii",
            "idaho",
            "illinois",
            "indiana",
            "iowa",
            "kansas",
            "kentucky",
            "louisiana",
            "maine",
            "maryland",
            "massachusetts",
            "michigan",
            "minnesota",
            "mississippi",
            "missouri",
            "montana",
            "nebraska",
            "nevada",
            "new hampshire",
            "new jersey",
            "new mexico",
            "new york",
            "north carolina",
            "north dakota",
            "ohio",
            "oklahoma",
            "oregon",
            "pennsylvania",
            "rhode island",
            "south carolina",
            "south dakota",
            "tennessee",
            "texas",
            "utah",
            "vermont",
            "virginia",
            "washington",
            "west virginia",
            "wisconsin",
            "wyoming",
        ],
        [
            "AL",
            "AK",
            "AZ",
            "AR",
            "CA",
            "CO",
            "CT",
            "DE",
            "DC",
            "FL",
            "GA",
            "HI",
            "ID",
            "IL",
            "IN",
            "IA",
            "KS",
            "KY",
            "LA",
            "ME",
            "MD",
            "MA",
            "MI",
            "MN",
            "MS",
            "MO",
            "MT",
            "NE",
            "NV",
            "NH",
            "NJ",
            "NM",
            "NY",
            "NC",
            "ND",
            "OH",
            "OK",
            "OR",
            "PA",
            "RI",
            "SC",
            "SD",
            "TN",
            "TX",
            "UT",
            "VT",
            "VA",
            "WA",
            "WV",
            "WI",
            "WY",
        ],
        strict=True,
    )
)
CODES = frozenset(STATES.values())


def short_name(name: str) -> str:
    parts = [part.strip() for part in name.split(",")]
    if len(parts) < 3 or parts[-1].casefold() not in {"united states", "united states of america", "usa", "us"}:
        return name
    state = parts[-2]
    code = STATES.get(state.casefold()) or (state.upper() if state.upper() in CODES else None)
    return f"{parts[0]}, {code}" if code and parts[0] else name


def saved_names(cities) -> dict[str, str]:
    names = [short_name(city.name) for city in cities]
    initial = Counter(name.casefold() for name in names)
    expanded = []
    for city, name in zip(cities, names, strict=True):
        parts = [part.strip() for part in city.name.split(",")]
        details = ", ".join(part for part in parts[1:-2] if part)
        if initial[name.casefold()] > 1 and name != city.name and details:
            name = f"{parts[0]}, {details}, {name.rsplit(',', 1)[-1].strip()}"
        expanded.append(name)
    final = Counter(name.casefold() for name in expanded)
    return {
        city.id: (f"{name} · Coordinates {city.id}" if final[name.casefold()] > 1 else name)
        for city, name in zip(cities, expanded, strict=True)
    }


def medium_name(city, cities, labels=None) -> str:
    """Use a city-only US label when it is unique among saved cities."""
    labels = labels if labels is not None else saved_names(cities)
    fallback = labels.get(city.id) or city.name
    parts = [part.strip() for part in city.name.split(",")]
    already_short_us = len(parts) == 2 and parts[1].upper() in CODES
    if short_name(city.name) == city.name and not already_short_us:
        return fallback
    name = city.name.split(",", 1)[0].strip()
    count = sum(other.name.split(",", 1)[0].strip().casefold() == name.casefold() for other in cities)
    return name if name and count == 1 else fallback
