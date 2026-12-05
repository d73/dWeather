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


def validate_forecast(node, datasets, panel_id):
    dataset = datasets.get(named(node, "dataset"))
    require(dataset is not None, f"unknown dataset for {panel_id!r}")
    interval = dataset["interval"]
    require(node.get("presentation") in PRESENTATIONS, f"invalid presentation for {panel_id!r}")
    fields = node.get("fields")
    require(
        isinstance(fields, list) and bool(fields)
        and all(isinstance(field, str) and field in FIELDS[interval] for field in fields)
        and len(fields) == len(set(fields)),
        f"invalid fields for {panel_id!r}",
    )


def validate_breakpoints(node, columns):
    widths = set()
    breakpoints = node.get("breakpoints", [])
    require(isinstance(breakpoints, list), "breakpoints must be a list")
    ids = {column.get("id") for column in columns}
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
                panel in ids and positive_int(span) and span <= len(tracks) for panel, span in spans.items()
            ),
            "invalid breakpoint panel spans",
        )


def validate_node(node, datasets, ids, *, root_column=False):
    require(isinstance(node, dict), "layout node must be an object")
    require("panel" not in node, "layout node attributes belong directly on the node")
    validate_size(node)
    axes = [axis for axis in ("columns", "rows") if axis in node]
    require(len(axes) <= 1, "layout node cannot have both columns and rows")
    node_id = named(node, "id") if "id" in node or not axes else None
    if node_id:
        require(node_id not in ids, f"duplicate layout node {node_id!r}")
        ids.add(node_id)
    if "title" in node:
        named(node, "title")
    require(
        "stack_above_main_at_or_below_px" not in node or node_id == "city-selector",
        "only the city selector can set its stacking width",
    )
    if node_id == "city-selector":
        require(root_column and not axes, "city-selector must be a root column leaf")
        require(positive_int(node.get("stack_above_main_at_or_below_px", 650)), "invalid city selector stacking width")
    elif node_id in DEDICATED_PANELS:
        require(not axes, f"{node_id!r} must be a leaf")
    elif not axes:
        validate_forecast(node, datasets, node_id)

    if axes or node_id in DEDICATED_PANELS or node_id == "city-selector":
        require(
            not any(field in node for field in ("dataset", "presentation", "fields")),
            "only forecast leaves can define forecast attributes",
        )
    require("breakpoints" not in node or axes == ["columns"], "only column groups can define breakpoints")
    if axes:
        children = node[axes[0]]
        require(isinstance(children, list) and bool(children), f"{axes[0]} must be a nonempty list")
        for child in children:
            validate_node(child, datasets, ids)
        if axes == ["columns"]:
            validate_breakpoints(node, children)


def validate_profile(profile):
    named(profile, "profile")
    datasets = profile["datasets"]
    require(isinstance(datasets, dict), "datasets must be an object")
    for dataset in datasets.values():
        require(
            dataset["interval"] in FIELDS and positive_int(dataset["count"]),
            "dataset needs a valid interval and positive integer count",
        )
    display = profile["display"]
    require(isinstance(display, dict) and "rows" not in display, "the display root uses columns")
    require(type(display.get("fit_window", False)) is bool, "display.fit_window must be a boolean")
    columns = display["columns"]
    require(isinstance(columns, list) and len(columns) >= 2, "display needs a city selector and dashboard columns")
    ids = set()
    for column in columns:
        validate_node(column, datasets, ids, root_column=True)
    require("city-selector" in ids, "display needs a city-selector root column")
    require("breakpoints" not in display, "root columns use the city selector stacking width")
    return profile


def invalid_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def finite_number(parse):
    def parse_number(value):
        number = parse(value)
        require(abs(number) <= sys.float_info.max, f"number outside finite range: {value!r}")
        return number

    return parse_number


def parse_profile(source, *, object_pairs_hook=None):
    source = JSONC_TOKEN.sub(lambda match: match[0] if match[0].startswith('"') else " ", source)
    source = TRAILING_COMMA.sub(lambda match: match[0] if match[0].startswith('"') else "", source)
    profile = json.loads(
        source, parse_constant=invalid_constant, parse_float=finite_number(float), parse_int=finite_number(int),
        object_pairs_hook=object_pairs_hook,
    )
    # Reject text that cannot be sent as UTF-8, including lone surrogate escapes.
    json.dumps(profile, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return validate_profile(profile)


def read_profile(path):
    return parse_profile(path.read_text(encoding="utf-8-sig"))


def filename_order(path):
    return path.name.casefold(), path.name


def profile_files(directory):
    """List regular candidate files before interpreting any profile contents."""
    try:
        if directory.is_symlink() or directory.is_junction():
            LOG.warning("Ignoring redirected layout directory %s", directory)
            return []
        files = sorted(directory.iterdir(), key=filename_order)
    except FileNotFoundError:
        return []
    except OSError as exc:
        LOG.warning("Cannot read layout directory %s: %s", directory, exc)
        return []
    candidates = []
    for path in files:
        if path.suffix.lower() not in {".json", ".jsonc"}:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            candidates.append(path)
        except OSError as exc:
            LOG.warning("Ignoring layout %s: %s", path.name, exc)
    return candidates


def load_profiles(files):
    profiles = {}
    for path in files:
        try:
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


def discover_profiles(directory: Path) -> list[dict]:
    """Return valid profiles in filename order, keeping the first exact name."""
    return load_profiles(profile_files(directory))


def discover_project_profiles(project_root: Path) -> list[dict]:
    """Overlay project-relative personal basenames before loading profiles."""
    shipped = project_root / "config" / "layouts"
    for directory in (shipped.parent, shipped):
        if directory.is_symlink() or directory.is_junction():
            LOG.warning("Ignoring redirected layout directory %s", directory)
            return []
    personal = profile_files(shipped / "personal")
    shadows = {path.name.casefold() for path in personal}
    effective = [path for path in profile_files(shipped) if path.name.casefold() not in shadows]
    return load_profiles(sorted(effective + personal, key=filename_order))
