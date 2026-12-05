"""Rehearse a location-excluded dWeather snapshot with disposable inputs and outputs.

Run from the checkout with python -m scripts.dweather_snapshot --help.
"""

import argparse
import json
import re
import unicodedata
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from dweather.config import Config
from dweather.layout_profiles import FIELDS, JSONC_TOKEN, PRESENTATIONS, SIZES, invalid_constant, parse_profile

PREFERENCES = frozenset((
    "version", "units", "theme", "clock_format", "weather_background", "show_warnings",
    "warning_notifications", "ignore_warning_words", "background_refresh", "tile_backdrop",
    "tile_alerts", "refresh_minutes", "start_on_login", "idle_shutdown_minutes",
    "auto_dismiss_seconds", "hidden_notice_seconds",
))
LOCATION_FIELDS = frozenset(("cities", "home_city", "selected_city"))
LAYOUTS = ("default.json", "derek.json")
SHIPPED_LAYOUT = Path(__file__).resolve().parents[1] / "config" / "layouts" / "default.json"
# Match common coordinate pairs and degrees, including the app's six-place city IDs.
COORDINATES = re.compile(r"(?<![\w.])[+-]?\d{1,3}(?:\.\d+)?\s*[,;]\s*[+-]?\d{1,3}(?:\.\d+)?(?![\w.])|\d\s*°")
NODE_FIELDS = frozenset((*SIZES, "id", "title", "rows", "columns", "dataset", "presentation", "fields",
                         "breakpoints", "stack_above_main_at_or_below_px"))


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON property")
    return result


def decode_json(content):
    return json.loads(content.decode("utf-8-sig"), object_pairs_hook=unique_object, parse_constant=invalid_constant)


def check_fields(value, allowed):
    if not isinstance(value, dict) or value.keys() - allowed:
        raise ValueError("Unexpected object or field")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"\w+", text.replace("_", " ")))


def screen_text(text, allowed, places):
    normalized = f" {normalize(text)} "
    if COORDINATES.search(unicodedata.normalize("NFKC", text)) or any(place in normalized for place in places):
        raise ValueError("Possible residual location information")
    if text not in allowed:
        raise ValueError("Unreviewed free text")


def string_list(value):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError("Expected a list of strings")
    return frozenset(value)


def sanitize_settings(content, reviewed):
    try:
        data = decode_json(content)
        check_fields(data, PREFERENCES | LOCATION_FIELDS)
        if type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError("Expected configuration version 1")
        cities = data.get("cities", [])
        if not isinstance(cities, list):
            raise ValueError("Expected an array of cities")
        names = []
        for city in cities:
            check_fields(city, {"name", "latitude", "longitude"})
            if type(city["name"]) is not str or not city["name"].strip():
                raise ValueError("Invalid saved city name")
            for field, limit in (("latitude", 90), ("longitude", 180)):
                number = city[field]
                if type(number) not in (int, float) or not -limit <= number <= limit:
                    raise ValueError("Invalid saved city coordinates")
            names.extend(city["name"].split(","))
        for field in ("home_city", "selected_city"):
            if data.get(field) is not None and not isinstance(data[field], str):
                raise ValueError("Invalid saved city reference")
        places = {f" {normalized} " for name in names if (normalized := normalize(name))}
        for text in string_list(data.get("ignore_warning_words", [])):
            screen_text(text, reviewed, places)
        preferences = {field: value for field, value in data.items() if field in PREFERENCES}
        config = Config(**preferences, cities=[], home_city=None, selected_city=None)
        config.validate()
        snapshot = {key: value for key, value in asdict(config).items() if key in PREFERENCES | LOCATION_FIELDS}
        sanitized = json.dumps(snapshot, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        return sanitized.encode("utf-8"), places
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError else ""
        safe_reasons = {"Possible residual location information", "Unreviewed free text"}
        detail = reason if reason in safe_reasons else "Invalid v1 settings"
        raise ValueError(f"Settings snapshot rejected: {detail}") from None


def layout_text(source):
    for match in JSONC_TOKEN.finditer(source):
        token = match[0]
        if token.startswith('"'):
            yield json.loads(token)
        else:
            yield token.replace("\r\n", "\n").strip()


def check_nodes(nodes):
    for node in nodes:
        check_fields(node, NODE_FIELDS)
        for axis in ("rows", "columns"):
            check_nodes(node.get(axis, []))
        for breakpoint in node.get("breakpoints", []):
            check_fields(breakpoint, {"max_width_px", "columns", "panel_spans"})
            for track in breakpoint["columns"]:
                check_fields(track, SIZES)


def screen_layout(content, allowed, places, name):
    try:
        source = content.decode("utf-8-sig")
        profile = parse_profile(source, object_pairs_hook=unique_object)
        check_fields(profile, {"profile", "datasets", "display"})
        for dataset in profile["datasets"].values():
            check_fields(dataset, {"interval", "count"})
        check_fields(profile["display"], {"fit_window", "columns"})
        check_nodes(profile["display"]["columns"])
        for text in layout_text(source):
            screen_text(text, allowed, places)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError else ""
        safe_reasons = {"Possible residual location information", "Unreviewed free text"}
        detail = reason if reason in safe_reasons else "Invalid layout schema"
        raise ValueError(f"{name} snapshot rejected: {detail}") from None


def local_path(path):
    """Check the original path for redirection before reading or creating it."""
    if ".." in path.parts:
        raise ValueError("Parent traversals are unsupported")
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        if part.is_symlink() or part.is_junction():
            raise ValueError("Redirected snapshot paths are unsupported")
    return path


def read_local(path):
    path = local_path(path)
    if not path.is_file():
        raise ValueError("Snapshot inputs must be regular files")
    return path.read_bytes()


def new_destination(path):
    path = local_path(path)
    if path.exists() or not path.parent.is_dir():
        raise ValueError("Each disposable output must be a new directory under an existing parent")
    return path


def publish_new_directory(destination, files):
    # Stage alongside the destination so errors during writes leave it absent.
    with TemporaryDirectory(prefix=".dweather-snapshot-", dir=destination.parent) as staging:
        staged = Path(staging) / "snapshot"
        for relative, content in files.items():
            target = staged / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        staged.rename(new_destination(destination))


def rehearse(settings, default_layout, derek_layout, archive, restore, *, reviewed_text=None):
    archive, restore = new_destination(archive), new_destination(restore)
    if archive == restore or archive in restore.parents or restore in archive.parents:
        raise ValueError("Archive and restore must use separate disposable directories")
    # Review entries are literal strings or complete JSONC comments, stored separately from the archive.
    reviewed = string_list(decode_json(read_local(reviewed_text))) if reviewed_text is not None else frozenset()
    sanitized, places = sanitize_settings(read_local(settings), reviewed)
    allowed = set(layout_text(SHIPPED_LAYOUT.read_text(encoding="utf-8-sig"))) | reviewed
    allowed.update(FIELDS)
    allowed.update(PRESENTATIONS)
    allowed.update(field for fields in FIELDS.values() for field in fields)
    files = {Path("config.json"): sanitized}
    for name, source in zip(LAYOUTS, (default_layout, derek_layout), strict=True):
        content = read_local(source)
        screen_layout(content, allowed, places, name)
        files[Path("layouts", "personal", name)] = content
    publish_new_directory(archive, files)
    restored = {Path("config") / path: read_local(archive / path) for path in files}
    if restored != {Path("config") / path: content for path, content in files.items()}:
        raise ValueError("Archive bytes changed before restore")
    publish_new_directory(restore, restored)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True, help="Disposable copy of v1 settings")
    parser.add_argument("--default-layout", type=Path, required=True, help="Disposable copy of the personal default")
    parser.add_argument("--derek-layout", type=Path, required=True, help="Disposable copy of derek.json")
    parser.add_argument("--archive", type=Path, required=True, help="New disposable directory for the archive")
    parser.add_argument("--restore", type=Path, required=True, help="New disposable directory for the restore")
    parser.add_argument("--reviewed-text", type=Path, help="Local JSON array of individually screened strings/comments")
    args = parser.parse_args()
    try:
        rehearse(**vars(args))
    except (OSError, ValueError, RecursionError) as exc:
        parser.exit(1, f"Snapshot rehearsal stopped: {exc}\n")
    print("Location-excluded snapshot archived and restored into disposable directories.")


if __name__ == "__main__":
    main()
