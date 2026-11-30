"""Render cache-only weather data into Windows 10 adaptive tile bindings.

The MSIX contains raster assets generated from the editable SVG sources in
windows_shell/assets. XML content is escaped by ElementTree and all paths are
selected from fixed allowlists, never from provider input.
"""
from datetime import UTC, datetime, timedelta
from math import isfinite
from xml.etree import ElementTree as ET

ICONS = {
    "clear-day": "clear-day", "clear-night": "clear-night", "partly-cloudy-day": "partly-cloudy-day",
    "partly-cloudy-night": "partly-cloudy-night", "cloudy": "cloudy", "rain": "rain",
    "snow": "snow", "sleet": "sleet", "wind": "wind", "fog": "fog", "thunder-rain": "thunder-rain",
    "showers-day": "rain", "showers-night": "rain", "snow-showers-day": "snow", "snow-showers-night": "snow",
    "thunder-showers-day": "thunder-rain", "thunder-showers-night": "thunder-rain", "hail": "sleet",
    "thunder": "thunder-rain",
}
BACKGROUNDS = frozenset({"clear-day", "clear-night", "cloudy", "rain", "snow", "alert"})
DAY_LABELS = {"Mo": "Mon", "Tu": "Tue", "We": "Wed", "Th": "Thu", "Fr": "Fri", "Sa": "Sat", "Su": "Sun"}


def _number(value, suffix=""):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not isfinite(value):
        return "—"
    return f"{round(value)}{suffix}"


def _text(parent, value, style="caption", align=None):
    attrs = {"hint-style": style}
    if align:
        attrs["hint-align"] = align
    node = ET.SubElement(parent, "text", attrs)
    text = str(value) if value is not None and value != "" else "—"
    node.text = text if len(text) <= 80 else text[:79] + "…"
    return node


def _icon(parent, name, *, compact=False):
    asset = ICONS.get(name, "unknown") if isinstance(name, str) else "unknown"
    attrs = {
        "src": f"ms-appx:///Assets/{'weather-compact' if compact else 'weather'}/{asset}.png",
        "hint-removeMargin": "true",
        "alt": f"{asset.replace('-', ' ')} weather",
    }
    if compact:
        attrs["hint-align"] = "center"
    ET.SubElement(parent, "image", attrs)


def background_asset(name, alert):
    icon = ICONS.get(name, "unknown") if isinstance(name, str) else "unknown"
    return ("alert" if alert else "clear-night" if icon in {"clear-night", "partly-cloudy-night"}
            else "clear-day" if icon in {"clear-day", "partly-cloudy-day"}
            else "rain" if icon in {"rain", "thunder-rain", "sleet"}
            else "snow" if icon == "snow" else "cloudy")


def _background(parent, name, *, enabled, alert):
    if not enabled:
        return
    scene = background_asset(name, alert)
    ET.SubElement(parent, "image", {"placement": "background", "hint-overlay": "55",
                                   "src": f"ms-appx:///Assets/backgrounds/{scene}.png"})


def _group(parent, weights):
    group = ET.SubElement(parent, "group")
    return [ET.SubElement(group, "subgroup", {"hint-weight": str(weight)}) for weight in weights]


def _compact_hero(parent, current, data, *, large=False, alert=None):
    icon, temperature, details = _group(parent, (16, 22, 62))
    _icon(icon, current.get("icon"), compact=True)
    _text(temperature, _number(current.get("temp"), "°"), "title")
    city = data.get("medium_city") or data.get("city")
    _text(details, f"⚠ {city}" if alert else city, "caption", "right")
    condition = current.get("condition") or "Weather"
    _text(details, f"Stale · {condition}" if data.get("stale") else condition,
          "caption" if large else "captionSubtle", "right")


def _days_strip(parent, days):
    columns = _group(parent, [1] * len(days)) if days else []
    for column, day in zip(columns, days, strict=True):
        label = day.get("label") or day.get("weekday")
        label = DAY_LABELS.get(label, label)
        _text(column, label, "caption", "center")
        _icon(column, day.get("icon"), compact=True)
        _text(column, f"{_number(day.get('high'), '°')} / {_number(day.get('low'), '°')}", "captionSubtle", "center")


def _range_bar(day, lower, upper):
    low, high = day.get("low"), day.get("high")
    if (isinstance(low, bool) or isinstance(high, bool) or not isinstance(low, (int, float))
            or not isinstance(high, (int, float)) or not isfinite(low) or not isfinite(high) or high < low):
        return None
    span = max(1, upper - lower)
    start = max(0, min(5, int((low - lower) / span * 6)))
    end = max(start + 1, min(6, round((high - lower) / span * 6)))
    return start, end


def _days_rows(parent, days):
    values = [value for day in days for value in (day.get("low"), day.get("high"))
              if not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)]
    lower, upper = (min(values), max(values)) if values else (0, 1)
    for day in days:
        label, image, low, bar, high = _group(parent, (13, 13, 14, 46, 14))
        for column in (label, image, low, bar, high):
            column.set("hint-textStacking", "center")
        _text(label, day.get("label") or day.get("weekday"), "caption")
        _icon(image, day.get("icon"), compact=True)
        _text(low, _number(day.get("low"), "°"), "caption", "right")
        segment = _range_bar(day, lower, upper)
        if segment is None:
            _text(bar, "—", "caption", "center")
        else:
            start, end = segment
            ET.SubElement(bar, "image", {
                "src": f"ms-appx:///Assets/ranges/range-{start}-{end}.png",
                "hint-removeMargin": "true",
                "alt": f"Low {_number(day.get('low'), '°')}, high {_number(day.get('high'), '°')}",
            })
        _text(high, _number(day.get("high"), "°"), "caption", "right")


def render_tile(data, *, show_alerts=True, show_backdrop=True, now=None, max_age=timedelta(hours=6)):
    """Return (XML, expiry); never publish observations that are too old or in the future."""
    now = now or datetime.now(UTC)
    updated = data.get("updated_at")
    if isinstance(updated, bool) or not isinstance(updated, (int, float)):
        raise ValueError("Missing observation timestamp")
    try:
        observed = datetime.fromtimestamp(updated, UTC)
    except (ValueError, OverflowError, OSError):
        raise ValueError("Invalid observation timestamp") from None
    expiry = observed + max_age
    if expiry <= now or observed > now + timedelta(minutes=5):
        raise ValueError("Observation is expired or in the future")
    current = data.get("current") or {}
    if not isinstance(current, dict) or not data.get("city"):
        raise ValueError("Missing city or current conditions")
    days = [day for day in (data.get("days") or []) if isinstance(day, dict)][:5]
    advisory = data.get("advisory") or {}
    has_alert = bool(show_alerts and advisory.get("count") and advisory.get("headline"))
    root = ET.Element("tile")
    visual = ET.SubElement(root, "visual")
    small = ET.SubElement(visual, "binding", {"template": "TileSmall", "branding": "none",
                                             "hint-textStacking": "center"})
    medium = ET.SubElement(visual, "binding", {"template": "TileMedium", "branding": "none"})
    wide = ET.SubElement(visual, "binding", {"template": "TileWide", "branding": "none"})
    large = ET.SubElement(visual, "binding", {"template": "TileLarge", "branding": "none"})
    for binding in (small, medium, wide, large):
        _background(binding, current.get("icon"), enabled=show_backdrop, alert=has_alert)
    _icon(small, current.get("icon"))
    _text(small, _number(current.get("temp"), "°"), "subtitle", "center")
    icon, temperature = _group(medium, (35, 65))
    _icon(icon, current.get("icon"))
    _text(temperature, _number(current.get("temp"), "°"), "title")
    condition = current.get("condition") or "Weather"
    _text(medium, f"Stale · {condition}" if data.get("stale") else condition, "caption")
    _text(medium, f"↑ {_number(current.get('high') if current.get('high') is not None else data.get('high'), '°')}  "
                  f"↓ {_number(current.get('low') if current.get('low') is not None else data.get('low'), '°')}",
          "captionSubtle")
    _text(medium, data.get("medium_city") or data["city"], "caption")
    alert_text = advisory.get("event") or advisory.get("headline") if has_alert else None
    _compact_hero(wide, current, data, alert=alert_text)
    _days_strip(wide, days[:3])
    _compact_hero(large, current, data, large=True, alert=alert_text)
    _days_rows(large, days)
    return ET.tostring(root, encoding="unicode"), expiry
