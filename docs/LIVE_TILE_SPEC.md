# dWeather — Windows 10 Live Tile Specification

Builds on [Windows integration](WINDOWS_INTEGRATION.md). Targets **Windows 10 Pro 22H2 (build 19045)** using a thin **MSIX companion app** (`dWeather.Tile`) backed by the existing local Python `dWeather` service (`127.0.0.1:8766`).

> **Current direction:** Pin the primary dWeather tile through Windows Start; the dashboard preview and in-app pinning have been removed. A no-tray Windows background task is registered on a 15-minute interval; scheduled activation and delivery remain unverified. The primary-tile graphics and size support are being tested. The sections below record the earlier specification and do not yet describe all approved changes.

---

## 1. Architecture & Data Flow

- **Single source of truth:** The existing Python `dWeather` service continues to own Visual Crossing fetches, `config/.env` API key, disk cache, alert deduplication, and `config/config.json`. **No API keys or writable state live inside the MSIX package.**
- **Thin MSIX companion (`dWeather.Tile`):** Provides the Windows package identity required for Start Menu Live Tiles:
  - **Tile click:** Checks if `127.0.0.1:8766` is responding; if not, launches [start.bat](../start.bat) hidden (single-instance), waits for readiness, and opens `http://127.0.0.1:8766` in the default browser.
  - **Tile updates:** Fetches `GET http://127.0.0.1:8766/api/tile` (cache-only — never triggers Visual Crossing quota directly) and pushes Windows 10 Adaptive Tile XML via `TileUpdateManager.CreateTileUpdaterForApplication()`.
  - **Update triggers:**
    1. Existing `dWeather` background worker triggers a tile refresh after each scheduled cache update (~15–30 min).
    2. Immediate push whenever the user changes home city, switches `°F`/`°C`, dismisses an advisory, or clicks manual Refresh in the web UI.
    3. On Windows sign-in (if opt-in startup is enabled).

---

## 2. Backend Endpoint (`GET /api/tile`)

Cache-only, read-only `GET` endpoint (follows `TEMPLATE.md`: GET never calls external providers or mutates disk):

```json
{
  "city": "Seattle",
  "units": "F",
  "current": { "temp": 61, "condition": "Sunny", "icon": "clear-day", "high": 65, "low": 45 },
  "days": [
    { "label": "Th", "icon": "clear-day", "high": 65, "low": 45, "precip": 10 },
    { "label": "Fr", "icon": "partly-cloudy-day", "high": 66, "low": 46, "precip": 20 },
    { "label": "Sa", "icon": "rain", "high": 59, "low": 44, "precip": 70 },
    { "label": "Su", "icon": "cloudy", "high": 62, "low": 45, "precip": 30 },
    { "label": "Mo", "icon": "clear-day", "high": 68, "low": 47, "precip": 5 }
  ],
  "advisory": { "count": 1, "headline": "Wind Advisory" },
  "updated_at": 1763625600,
  "stale": false
}
```

---

## 3. Windows 10 Adaptive Tile Layouts (4 Sizes)

All 4 sizes are supplied in a single `<tile><visual>` XML payload so Windows 10 seamlessly renders whichever size the user pins/resizes on the Start Menu:

| Size | Dimensions | Content |
| :--- | :--- | :--- |
| **Small** (`TileSmall`) | `71×71` | Centered current temp (`61°`) + weather glyph |
| **Medium** (`TileMedium`) | `150×150` | City name, large current temp (`61°`), weather icon + condition (`Sunny`), `65° / 45°`, subtle `⚠` badge if advisory active |
| **Wide** (`TileWide`, default) | `310×150` | Left: city, large `61°`, icon + `Sunny`, `65° / 45°`. Right: 5-day compact strip (`Th`–`Mo` with icon, high/low) — mirrors the web app's Tile Preview |
| **Large** (`TileLarge`) | `310×310` | Top: Wide current weather + active advisory line (if any) + `Updated` timestamp. Bottom: 5-day forecast columns with precipitation % row |

### Stale, Offline & Error Behavior
- **Stale / offline:** Never blank out the tile on a transient failure. Keep the last known reading with a subtle `"Stale · 2h ago"` or `"Offline"` caption, and set `TileNotification.ExpirationTime` (e.g., 6 hours) so very old weather does not masquerade as live.
- **No home city configured:** Show `"dWeather"` + `"Click to choose a city"`.
- **Branding:** `branding="name"` (`dWeather` bottom-left) and crisp monochrome/flat weather icons bundled as local PNGs inside the MSIX `Assets/` folder (Windows 10 Tile XML requires local `ms-appx:///` PNGs, not inline SVGs).

---

## 4. Local Toolchain & Packaging Requirements

- **OS:** Windows 10 Pro 22H2 (build 19045) — confirmed on this PC.
- **Build tools needed (not yet on PATH):**
  - `.NET 8 SDK` (`dotnet`)
  - Windows 10/11 SDK (`makeappx.exe`, `signtool.exe`)
- **Local install / sideloading:**
  - Enable Windows **Developer Mode** (or trust a local self-signed dev certificate in `LocalMachine\TrustedPeople` once).
  - Package & install via a single repo script (`tile/install-dev.ps1`) and clean uninstall via `tile/uninstall-dev.ps1`.
  - All background tile updates run strictly hidden (no console window, zero focus theft).

---

## 5. Milestones & Acceptance Criteria

1. **M1 — Backend `/api/tile` + Tests:** Add cache-only `GET /api/tile` endpoint and unit tests (fresh, stale, missing cache, °F/°C, active advisory).
2. **M2 — Minimal MSIX Companion (`dWeather.Tile`):** Installable dev MSIX that pins to Start, renders all 4 tile sizes from a local fixture, and clicking starts/opens `http://127.0.0.1:8766` without duplicate instances.
3. **M3 — Live Sync & Real-Device Verification:** Wire worker → tile updater push, verify all 4 sizes on the Windows 10 Start Menu, test stale/offline recovery, reboot persistence, and clean uninstall.
