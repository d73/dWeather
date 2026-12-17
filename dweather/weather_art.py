"""Weather artwork selection and compositing, shared by tile and web surfaces.

The PNGs are separate assets; this module neither downloads artwork nor fetches weather.
Condition IDs correspond to Visual Crossing's language descriptors:
https://github.com/visualcrossing/Languages/blob/main/src/en.csv
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Stable IDs, in provider order. English labels let us use the response dWeather
# already caches; `type_N` identifiers also work if an ID-language feed is added.
CONDITION_NAMES = (
    "Blowing Or Drifting Snow",
    "Drizzle",
    "Heavy Drizzle",
    "Light Drizzle",
    "Heavy Drizzle/Rain",
    "Light Drizzle/Rain",
    "Dust storm",
    "Fog",
    "Freezing Drizzle/Freezing Rain",
    "Heavy Freezing Drizzle/Freezing Rain",
    "Light Freezing Drizzle/Freezing Rain",
    "Freezing Fog",
    "Heavy Freezing Rain",
    "Light Freezing Rain",
    "Funnel Cloud/Tornado",
    "Hail Showers",
    "Ice",
    "Lightning Without Thunder",
    "Mist",
    "Precipitation In Vicinity",
    "Rain",
    "Heavy Rain And Snow",
    "Light Rain And Snow",
    "Rain Showers",
    "Heavy Rain",
    "Light Rain",
    "Sky Coverage Decreasing",
    "Sky Coverage Increasing",
    "Sky Unchanged",
    "Smoke Or Haze",
    "Snow",
    "Snow And Rain Showers",
    "Snow Showers",
    "Heavy Snow",
    "Light Snow",
    "Squalls",
    "Thunderstorm",
    "Thunderstorm Without Precipitation",
    "Diamond Dust",
    "Hail",
    "Overcast",
    "Partially cloudy",
    "Clear",
)

BY_NAME = {name.casefold(): number for number, name in enumerate(CONDITION_NAMES, 1)}

# Each ID maps to visual ingredients rather than a precomposed image. IDs 20 and
# 27–29 describe nearby or changing conditions, so they do not imply active rain
# or a particular cloud cover. Unavailable phenomena are reported as approximations.
CONDITION_LAYERS = {
    1: ("snow", "wind"),
    2: ("rain",),
    3: ("rain",),
    4: ("rain",),
    5: ("rain",),
    6: ("rain",),
    7: ("fog", "wind"),
    8: ("fog",),
    9: ("sleet-hail",),
    10: ("sleet-hail",),
    11: ("sleet-hail",),
    12: ("fog",),
    13: ("sleet-hail",),
    14: ("sleet-hail",),
    15: ("storm", "wind"),
    16: ("sleet-hail",),
    17: ("sleet-hail",),
    18: ("storm", "lightning"),
    19: ("fog",),
    20: (),
    21: ("rain",),
    22: ("rain", "snow"),
    23: ("rain", "snow"),
    24: ("rain",),
    25: ("rain",),
    26: ("rain",),
    27: (),
    28: (),
    29: (),
    30: ("fog",),
    31: ("snow",),
    32: ("rain", "snow"),
    33: ("snow",),
    34: ("snow",),
    35: ("snow",),
    36: ("storm", "wind"),
    37: ("storm", "lightning"),
    38: ("storm", "lightning"),
    39: ("snow",),
    40: ("sleet-hail",),
    41: ("clouds-heavy",),
    42: ("clouds-partly",),
    43: ("clear",),
}

OVERLAY_ORDER = (
    "sun",
    "moon-stars",
    "clouds-partly",
    "clouds-heavy",
    "fog",
    "rain",
    "snow",
    "sleet-hail",
    "wind",
    "lightning",
)


@dataclass(frozen=True)
class LayerPlan:
    sky: str
    overlays: tuple[str, ...]
    unknown: tuple[str, ...] = ()
    approximations: tuple[str, ...] = ()


def city_is_day(timezone_name: str | None, days: Sequence, *, now: datetime | None = None) -> bool | None:
    """Use the city's current local date and sun times; leave unknown data unknown."""
    moment = now or datetime.now(UTC)
    timestamp = moment.timestamp()
    epochs = [
        (d.sunrise_epoch, d.sunset_epoch)
        for d in days
        if isinstance(d.sunrise_epoch, (int, float))
        and isinstance(d.sunset_epoch, (int, float))
        and d.sunrise_epoch < d.sunset_epoch
    ]
    if epochs:
        sunrise_epoch, sunset_epoch = min(epochs, key=lambda x: abs(timestamp - (x[0] + x[1]) / 2))
        if abs(timestamp - (sunrise_epoch + sunset_epoch) / 2) <= 18 * 3600:
            return sunrise_epoch <= timestamp < sunset_epoch
    if not timezone_name:
        return None
    try:
        local = moment.astimezone(ZoneInfo(timezone_name))
        day = next(d for d in days if d.date == local.date().isoformat())
        sunrise, sunset = time.fromisoformat(day.sunrise), time.fromisoformat(day.sunset)
        if sunrise >= sunset:
            return None
        return sunrise <= local.time().replace(tzinfo=None) < sunset
    except (TypeError, ValueError, ZoneInfoNotFoundError, StopIteration, AttributeError):
        return None


@lru_cache(maxsize=256)
def plan_layers(conditions: str | None, icon: str | None, *, is_day: bool | None = None) -> LayerPlan:
    """Select assets from cached weather. `is_day` should be based on the city's local sun times.

    Unknown provider values are retained in `unknown`; the icon supplies a safe
    fallback. If day/night isn't known, a day sky is only a visual fallback and
    is explicitly reported, rather than silently assuming the PC's timezone.
    """
    flags: set[str] = set()
    unknown: list[str] = []
    approximations: list[str] = []
    recognized = False
    for raw in (conditions or "").split(","):
        item = raw.strip()
        if not item:
            continue
        matched = re.fullmatch(r"type_(\d+)", item, re.IGNORECASE)
        number = int(matched.group(1)) if matched else BY_NAME.get(item.casefold())
        if number not in CONDITION_LAYERS:
            unknown.append(item)
            continue
        recognized = True
        flags.update(CONDITION_LAYERS[number])
        if number in {7, 15, 20, 27, 28, 29, 30, 36, 39}:
            approximations.append(item)

    icon = (icon or "").lower()
    known_icons = {
        "clear-day",
        "clear-night",
        "partly-cloudy-day",
        "partly-cloudy-night",
        "cloudy",
        "rain",
        "snow",
        "sleet",
        "hail",
        "fog",
        "wind",
        "snow-showers-day",
        "snow-showers-night",
        "thunder-rain",
        "thunder-showers-day",
        "thunder-showers-night",
        "showers-day",
        "showers-night",
        "rain-snow",
        "rain-snow-showers-day",
        "rain-snow-showers-night",
        "thunder",
    }
    if icon and icon not in known_icons:
        unknown.append(f"icon:{icon}")
    recognized = recognized or icon in known_icons
    if is_day is None and icon.endswith("-day"):
        is_day = True
    elif is_day is None and icon.endswith("-night"):
        is_day = False
    if is_day is None:
        is_day = True
        approximations.append("day/night unavailable")

    # The icon can add a visual class omitted from a free-text description.
    if "thunder" in icon:
        flags.update(("storm", "lightning"))
    if "rain" in icon or ("showers" in icon and "snow" not in icon):
        flags.add("rain")
    if "snow" in icon:
        flags.add("snow")
    if icon in {"sleet", "hail"}:
        flags.add("sleet-hail")
    if icon == "fog":
        flags.add("fog")
    if icon == "wind":
        flags.add("wind")
    if icon == "cloudy":
        flags.add("clouds-heavy")
    elif icon.startswith("partly-cloudy"):
        flags.add("clouds-partly")
    elif icon.startswith("clear-"):
        flags.add("clear")

    if not recognized:
        flags.add("clouds-heavy")
        approximations.append("no known weather condition")
    elif not flags.intersection(
        {"clear", "clouds-partly", "clouds-heavy", "rain", "snow", "sleet-hail", "storm", "lightning"}
    ):
        flags.add("clouds-heavy")
        approximations.append("sky cover unavailable")

    weather = flags & {"rain", "snow", "sleet-hail", "lightning"}
    overcast = bool(weather or "clouds-heavy" in flags or "storm" in flags)
    if "storm" in flags:
        sky = "sky-storm"
    elif overcast:
        sky = "sky-overcast-day" if is_day else "sky-overcast-night"
    else:
        sky = "sky-clear-day" if is_day else "sky-clear-night"
    if overcast:
        flags.discard("clouds-partly")
        flags.add("clouds-heavy")
    elif not ("fog" in flags and "clouds-partly" not in flags):
        flags.add("sun" if is_day else "moon-stars")
    flags.discard("clear")
    return LayerPlan(sky, tuple(name for name in OVERLAY_ORDER if name in flags), tuple(unknown), tuple(approximations))


def compose_background(plan: LayerPlan, asset_dir: Path, *, size=(620, 300), center=(0.6, 0.5)):
    """Compose approved 620×300 PNG layers and crop for a target tile or web card.

    Returns a Pillow Image; callers decide where to save it. Layers must share the
    same canvas so transparency and placement remain aligned. The base is opaque.
    Pillow is intentionally optional until artwork is integrated into the app.
    """
    from PIL import Image, ImageOps

    if plan.sky not in {
        "sky-clear-day",
        "sky-clear-night",
        "sky-overcast-day",
        "sky-overcast-night",
        "sky-storm",
    } or any(x not in OVERLAY_ORDER for x in plan.overlays):
        raise ValueError("Unknown artwork layer")
    with Image.open(Path(asset_dir) / f"{plan.sky}.png") as source:
        base = source.convert("RGBA")
    if base.size != (620, 300) or base.getchannel("A").getextrema() != (255, 255):
        raise ValueError("Sky must be an opaque 620×300 PNG")
    for name in plan.overlays:
        with Image.open(Path(asset_dir) / f"{name}.png") as source:
            layer = source.convert("RGBA")
        if layer.size != base.size:
            raise ValueError(f"Layer {name} must be 620×300")
        base = Image.alpha_composite(base, layer)
    return ImageOps.fit(base, size, method=Image.Resampling.LANCZOS, centering=center)
