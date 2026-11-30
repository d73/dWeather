"""Windows warning toasts and durable alert deduplication."""

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from dweather.models import Alert, City


class FutureAlertState(ValueError):
    """A newer version owns this notification state."""


def show_toast(city: City, alert: Alert) -> None:
    # Imported lazily: Windows-Toasts uses WinRT and is only installed on Windows.
    from windows_toasts import InteractableWindowsToaster, Toast
    from winrt.windows.ui.notifications import NotificationSetting

    toast = Toast()
    toast.text_fields = [f"dWeather · {city.name}", alert.headline or alert.event]
    # The library's default registered Windows identity works before an MSIX exists.
    toaster = InteractableWindowsToaster("dWeather")
    if toaster.toastNotifier.setting != NotificationSetting.ENABLED:
        raise RuntimeError("Windows notifications are disabled")
    toaster.show_toast(toast)


def alert_key(city: City, alert: Alert) -> str:
    # Descriptive text can change without making an existing alert a new event.
    data = {"city": city.id, "event": alert.event, "onset": alert.onset, "ends": alert.ends}
    if not alert.onset and not alert.ends:
        data["headline"] = alert.headline
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def notify_new(city: City, alerts: list[Alert], path: Path, send=show_toast) -> int:
    legacy = False
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            if type(saved.get("version")) is int and saved["version"] > 1:
                raise FutureAlertState("Notification state was created by a newer version")
            if saved.get("version") != 1:
                raise ValueError("Invalid alert state version")
            saved = saved.get("sent")
        elif isinstance(saved, list):
            legacy = True
        if not isinstance(saved, list) or not all(isinstance(item, str) for item in saved):
            raise ValueError("Invalid alert state")
        previous = list(dict.fromkeys(saved))[-500:]
    except FileNotFoundError:
        previous = []
    except FutureAlertState:
        raise
    except (ValueError, TypeError):
        backup = path.with_name(path.name + ".bad")
        index = 1
        while backup.exists():
            backup = path.with_name(path.name + f".bad.{index}")
            index += 1
        path.replace(backup)
        previous = []
    sent = 0
    for alert in alerts:
        if sent >= 3:
            break
        key = alert_key(city, alert)
        if key in previous:
            continue
        send(city, alert)  # Do not mark as sent when the notification failed.
        previous.append(key)
        previous = previous[-500:]
        path.parent.mkdir(parents=True, exist_ok=True)
        if legacy:
            backup = path.with_name(path.name + ".premigration")
            if not backup.exists():
                shutil.copy2(path, backup)
            legacy = False
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
                temp_name = temp.name
                json.dump({"version": 1, "sent": previous}, temp)
            os.replace(temp_name, path)
        finally:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
        sent += 1
    return sent
