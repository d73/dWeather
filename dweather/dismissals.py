"""Persistent notice and advisory dismissals, shared across browser sessions."""

import json
import math
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path


def _write(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = file.name
            json.dump(state, file, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def read_dismissals(path: Path, restore_seconds: int = 0, *, now: float | None = None,
                    restart: bool = False, removed_city: str | None = None) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "alerts": {}, "notices": [], "notice_expiries": {}, "alert_expiries": {}}
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        raise ValueError("Dismissal state has an unsupported or invalid version")
    alerts, notices = value.get("alerts"), value.get("notices")
    expiries = value.get("notice_expiries", {})
    alert_expiries = value.get("alert_expiries", {})
    if (
        not isinstance(alerts, dict)
        or not isinstance(notices, list)
        or not all(isinstance(city, str) and isinstance(keys, list) and all(isinstance(key, str) for key in keys)
                   for city, keys in alerts.items())
        or not all(isinstance(key, str) for key in notices)
        or not isinstance(expiries, dict)
        or not all(isinstance(key, str) and (end is None or (type(end) in (int, float) and math.isfinite(end)))
                   for key, end in expiries.items())
        or not isinstance(alert_expiries, dict)
        or not all(isinstance(city, str) and isinstance(items, dict) and
                   all(isinstance(key, str) and type(end) in (int, float) and math.isfinite(end)
                       for key, end in items.items()) for city, items in alert_expiries.items())
    ):
        raise ValueError("Invalid dismissal state")
    # Legacy records have no timestamp. Start their restore window on the first read.
    changed = "notice_expiries" not in value or "alert_expiries" not in value
    if removed_city in alerts or removed_city in alert_expiries:
        alerts.pop(removed_city, None)
        alert_expiries.pop(removed_city, None)
        changed = True
    timestamp = now if now is not None else time.time()
    for city, keys in list(alerts.items()):
        active = []
        for key in keys:
            try:
                stored_end = alert_expiries.get(city, {}).get(key)
                if stored_end is not None:
                    expired = stored_end <= timestamp
                else:
                    parts = json.loads(key)
                    end = datetime.fromisoformat(parts[3].replace("Z", "+00:00"))
                    expired = end.tzinfo is not None and end.timestamp() <= timestamp
            except (ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError, OSError):
                expired = False
            if expired:
                changed = True
            else:
                active.append(key)
        if active:
            alerts[city] = active
        elif keys:
            alerts.pop(city)
        if city in alert_expiries:
            alert_expiries[city] = {key: end for key, end in alert_expiries[city].items() if key in active}
            if not alert_expiries[city]:
                alert_expiries.pop(city)
    for key in notices:
        if restart and not restore_seconds and (
            key not in expiries or expiries[key] is None or expiries[key] > timestamp
        ):
            expiries[key] = timestamp
            changed = True
        elif key not in expiries or (restart and restore_seconds and expiries[key] is None):
            expiries[key] = timestamp + restore_seconds if restore_seconds else None
            changed = True
    value["notice_expiries"] = expiries
    value["alert_expiries"] = alert_expiries
    if changed:
        _write(path, value)
    return value


def update_dismissals(path: Path, action: str, kind: str, city: str, key: str,
                      restore_seconds: int = 0, *, now: float | None = None, end_epoch: float | None = None) -> dict:
    if kind not in {"alert", "notice"} or action not in {"dismiss", "restore"}:
        raise ValueError("Unknown dismissal operation")
    if len(city) > 100 or len(key) > 1000 or (kind == "alert" and not city):
        raise ValueError("Invalid dismissal identity")
    if end_epoch is not None and (type(end_epoch) not in (int, float) or not math.isfinite(end_epoch)):
        raise ValueError("Invalid advisory end time")
    state = read_dismissals(path, restore_seconds, now=now)
    values = state["alerts"].setdefault(city, []) if kind == "alert" else state["notices"]
    expires = state["notice_expiries"]
    timestamp = now if now is not None else time.time()
    if action == "dismiss":
        if not key:
            raise ValueError("Missing dismissal identity")
        if key not in values:
            values.append(key)
            del values[:-500]
            if kind == "notice":
                expires[key] = timestamp + restore_seconds if restore_seconds else None
                state["notice_expiries"] = {k: v for k, v in expires.items() if k in values}
            else:
                if end_epoch is not None:
                    state["alert_expiries"].setdefault(city, {})[key] = end_epoch
                if city in state["alert_expiries"]:
                    state["alert_expiries"][city] = {
                        k: v for k, v in state["alert_expiries"][city].items() if k in values
                    }
    elif kind == "alert" and not key:
        state["alerts"].pop(city, None)
        state["alert_expiries"].pop(city, None)
    elif key in values:
        if kind == "notice" and expires.get(key) is not None and timestamp >= expires[key]:
            raise ValueError("Notice restore window expired")
        values.remove(key)
        if kind == "notice":
            expires.pop(key, None)
        elif city in state["alert_expiries"]:
            state["alert_expiries"][city].pop(key, None)
            if not state["alert_expiries"][city]:
                state["alert_expiries"].pop(city)
    _write(path, state)
    return state
