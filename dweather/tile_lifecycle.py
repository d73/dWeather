"""Launch the packaged Windows Start tile updater without provider credentials."""
import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger("uvicorn.error")
ALIAS = "dweather-tile.exe"
WINDOWS_ENV = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "TEMP", "TMP")


def companion_alias() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    if os.name != "nt" or not local:
        return None
    alias = Path(local) / "Microsoft" / "WindowsApps" / ALIAS
    return alias if alias.is_file() else None


def launch_tile_action(action: str, port: int) -> bool:
    """Launch only the fixed primary-tile update action."""
    if action != "primary" or not 1 <= port <= 65535:
        return False
    alias = companion_alias()
    if alias is None:
        return False
    try:
        env = {key: os.environ[key] for key in WINDOWS_ENV if key in os.environ}
        env["DWEATHER_PORT"] = str(port)
        result = subprocess.run(
            [str(alias), "--primary-refresh"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS, env=env,
            timeout=15, check=False,
        )
        if result.returncode == 0:
            log.info("Primary tile update accepted by Windows")
            return True
        log.warning("Primary tile updater exited with code %s", result.returncode)
        return False
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("Primary tile updater could not complete: %s", type(exc).__name__)
        return False
