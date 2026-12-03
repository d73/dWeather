"""Discover and validate the read-only dashboard layout profiles."""

import json
import logging
import re
import sys
from pathlib import Path

LOG = logging.getLogger(__name__)
JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/')
TRAILING_COMMA = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])')
SIZES = ("default_size_px", "default_size_percent", "default_size_weight")
FIELDS = {
    "hourly": {"time", "icon", "temperature", "precipitation_probability"},
    "daily": {"date", "icon", "low", "high", "precipitation_probability"},
}
DEDICATED_PANELS = {"current-conditions", "sun-sky"}
PRESENTATIONS = {"cards", "horizontal-bars", "chart"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def named(item, key):
    value = item.get(key)
    require(isinstance(value, str) and bool(value.strip()), f"{key} must be a nonempty string")
    return value


def positive_int(value):
    return type(value) is int and value > 0


def validate_size(item):
    sizes = [key for key in SIZES if key in item]
    require(len(sizes) <= 1, "item has multiple size units")
    for key in sizes:
        value = item[key]
        require(type(value) in (int, float) and 0 < value < float("inf"), f"{key} must be positive and finite")
        require(key != "default_size_percent" or value <= 100, f"{key} must be at most 100")


def validate_panel(panel, datasets):
    panel_id = named(panel, "id")
    named(panel, "title")
    if panel_id not in DEDICATED_PANELS:
        dataset = datasets.get(named(panel, "dataset"))
        require(dataset is not None, f"unknown dataset for {panel_id!r}")
        interval = dataset["interval"]
        require(panel.get("presentation") in PRESENTATIONS, f"invalid presentation for {panel_id!r}")
        fields = panel.get("fields")
        require(
            isinstance(fields, list) and bool(fields)
            and all(isinstance(field, str) and field in FIELDS[interval] for field in fields)
            and len(fields) == len(set(fields)),
            f"invalid fields for {panel_id!r}",
        )
    return panel_id


def validate_row(row, datasets):
    validate_size(row)
    columns = row["columns"]
    require(isinstance(columns, list) and bool(columns), "row must have columns")
    panels = []
    for column in columns:
        validate_size(column)
        panels.append(validate_panel(column["panel"], datasets))
    widths = set()
    breakpoints = row.get("breakpoints", [])
    require(isinstance(breakpoints, list), "breakpoints must be a list")
    for breakpoint in breakpoints:
        width = breakpoint["max_width_px"]
        require(positive_int(width) and width not in widths, "invalid or duplicate breakpoint width")
        widths.add(width)
        tracks = breakpoint["columns"]
        require(isinstance(tracks, list) and bool(tracks), "breakpoint must have columns")
        for track in tracks:
            validate_size(track)
        spans = breakpoint.get("panel_spans", {})
        require(
            isinstance(spans, dict) and all(
                panel in panels and positive_int(span) and span <= len(tracks) for panel, span in spans.items()
            ),
            "invalid breakpoint panel spans",
        )
    return panels


def validate_profile(profile):
    named(profile, "profile")
    datasets = profile["datasets"]
    require(isinstance(datasets, dict), "datasets must be an object")
    for dataset in datasets.values():
        require(
            dataset["interval"] in FIELDS and positive_int(dataset["count"]),
            "dataset needs a valid interval and positive integer count",
        )
    sidebar = profile["left"]
    named(sidebar, "id")
    named(sidebar, "title")
    validate_size(sidebar)
    require(
        positive_int(sidebar.get("stack_above_main_at_or_below_px", 650)),
        "sidebar stacking width must be a positive integer",
    )
    rows = profile["right"]["rows"]
    require(isinstance(rows, list) and bool(rows), "layout must have rows")
    row_ids, panel_ids = set(), set()
    for row in rows:
        row_id = named(row, "id")
        require(row_id not in row_ids, f"duplicate row {row_id!r}")
        row_ids.add(row_id)
        for panel_id in validate_row(row, datasets):
            require(panel_id not in panel_ids, f"duplicate panel {panel_id!r}")
            panel_ids.add(panel_id)
    return profile


def invalid_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def finite_number(parse):
    def parse_number(value):
        number = parse(value)
        require(abs(number) <= sys.float_info.max, f"number outside finite range: {value!r}")
        return number

    return parse_number


def read_profile(path):
    source = path.read_text(encoding="utf-8-sig")
    source = JSONC_TOKEN.sub(lambda match: match[0] if match[0].startswith('"') else " ", source)
    source = TRAILING_COMMA.sub(lambda match: match[0] if match[0].startswith('"') else "", source)
    profile = json.loads(
        source, parse_constant=invalid_constant, parse_float=finite_number(float), parse_int=finite_number(int),
    )
    # Reject text that cannot be sent as UTF-8, including lone surrogate escapes.
    json.dumps(profile, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return validate_profile(profile)


def discover_profiles(directory: Path) -> list[dict]:
    """Return valid profiles in filename order, keeping the first exact name."""
    try:
        files = sorted(directory.iterdir(), key=lambda path: (path.name.casefold(), path.name))
    except FileNotFoundError:
        return []
    except OSError as exc:
        LOG.warning("Cannot read layout directory %s: %s", directory, exc)
        return []
    profiles = {}
    for path in files:
        if path.suffix.lower() not in {".json", ".jsonc"}:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            profile = read_profile(path)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            LOG.warning("Ignoring layout %s: %s", path.name, exc)
            continue
        name = profile["profile"]
        if name in profiles:
            LOG.warning("Ignoring duplicate layout %r in %s; using %s", name, path.name, profiles[name][0])
            continue
        profiles[name] = (path.name, profile)
    return [profile for _, profile in profiles.values()]
