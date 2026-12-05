# dWeather — Product & UX Specification

**Workspace:** `C:\Users\DL\Documents\Github\dWeather`  
**Inspiration:** `SkylineWeather` (`C:\Users\DL\Documents\Github\SkylineWeather`, Apache 2.0) — used strictly as a design/UX reference; built from scratch in Python.  
**Target OS:** Windows 10 (base target) + Windows 11 Widget support.

## Template decisions and exceptions

- Derek explicitly deferred bundling on November 20; section 13's self-contained
  distribution build is not implemented. Settings live in `config/config.json`, the Visual Crossing
  key in `config/secrets/.env`, and runtime state in `data/`. With `DWEATHER_DATA_DIR`, the selected
  root contains `config.json` and `secrets/.env`. Layouts always come from the checkout, with
  personal profiles in `config/layouts/personal/` taking precedence over shipped files by basename.
  Startup relocates eligible legacy files when the destination is free.
  Startup owns and writes the ignored layout migration marker .root-layout-migrated in
  the selected data directory. It has no expiry. The operator removes it only when
  intentionally rebuilding the local data directory.
  Startup also writes the ignored `.credential-migrated` marker beside the credential file when
  it has resolved matching legacy credentials. This keeps an older copy from being imported again.
  The marker has no expiry. The operator removes it only when intentionally resetting the
  local credential migration.
  Startup keeps differing root copies in the ignored data/legacy-root/ directory.
  It adds a new archive only when relocating a legacy file. Archives do not expire.
  The operator can remove them after verifying the migrated data.
  If startup has already created a new server log, a differing prior data-directory log
  is kept under logs/legacy/ with the same ownership and lifetime as the root archives.
  On non-Windows systems, startup also creates an ignored .legacy-cache-move marker
  in a new cache directory while moving files, then removes it when those moves finish.
- The default idle timeout remains five minutes at Derek's request; it is configurable,
  and either enabled background feature prevents idle shutdown.
- The existing approved weather artwork, system fonts, and weather glyphs are retained
  instead of the template's optional corporate logo and font recommendations.
- The Windows tile and widget require a separate registered package and remain planned
  add-ons, not part of the current local application.
- The chart uses Derek’s approved temperature scale, precipitation indicator, and keyboard navigation.
- Visual Crossing exposes no stable alert ID and can omit both onset and end times. In
  that case alerts of the same event type in one city share a dismissal identity; the
  restore control can show them again. [Provider alert fields](https://www.visualcrossing.com/resources/documentation/weather-data/weather-alerts/).
- Focus safety and actual Windows login/notification delivery require a real-device check;
  automated browser checks use headless Chromium and process tests are opt-in.

---

## 1. Scope & Non-Goals

### In Scope
- **Language:** English only.
- **Weather Provider:** Visual Crossing Timeline Weather API (`https://www.visualcrossing.com/llms.txt`) only.
  - API key read from environment variable `VISUAL_CROSSING_API_KEY` (never stored in `config.json`).
- **Configuration:** JSON config file (`config.json`) storing user preferences, saved cities, units, theme, and Windows integration toggles.
- **Caching Layer:** Local disk/memory cache with TTL and visible "last updated" timestamp so stale/offline data is clearly labeled and API quota is respected.
- **Locations:**
  - First-run default city guessed via IP geolocation (with manual city search fallback).
  - City search + multi-city bookmarks stored in `config.json`.
  - City searches use Open-Meteo geocoding (GeoNames data) to show up to ten candidates;
    multiple matches require explicit selection. Weather remains sourced from Visual Crossing.
- **Weather Data & Views:**
  - Current conditions (temp, feels like, condition text/icon, high/low, wind speed & direction, humidity, pressure, visibility, UV index, dew point).
  - Sunrise & sunset times.
  - Hourly forecast (24–48h) + hourly precipitation.
  - 10-day daily forecast + 10-day temperature & precipitation charts.
  - Optional weather warnings/alerts banner (when returned by Visual Crossing).
- **Units & Theme:**
  - Default **Imperial** (`°F`, `mph`, `inHg`, `in`) with **Metric** (`°C`, `km/h`, `hPa`, `mm`) toggle.
  - Clean modern **Dark / Light** theme and approved weather artwork modes: Off, Cards only (default), or Full page. Full page uses local condition layers, a theme-aware scrim and frosted panels with solid fallback.
- **Local Web App:** Python backend (FastAPI) serving a responsive web UI on loopback and discovered private IPv4 LAN addresses. Trusted LAN clients have the same access as local clients; no login is required.
- **Windows Integration:**
  - **Windows 10 Live Tile** (matching Derek's reference screenshot: current icon, condition text, High/Low + wind, 5-day mini forecast strip, and `dWeather` label) that opens the local web app on click.
  - **Windows 11 Widget** using the same compact layout.
  - **Optional toggles:**
    - Update tile/widget in background when browser is closed.
    - Show Windows toast alerts for weather warnings when browser is closed.
    - Start local server on Windows login.

### Out of Scope (Stripped)
- Multi-language / Crowdin i18n
- Multiple weather providers (Open-Meteo, QWeather, Bing Geolocation)
- QWeather life indices (14 indices) & typhoon tracking
- Air quality & historical weather comparison
- Minute-by-minute precipitation nowcast
- Xbox Game Bar widget
- Text-to-Speech (`TTSHelper`)
- AppCenter / Store analytics, Announcements, AutoCheckUpdate
- Custom background image / blur / acrylic transparency controls

---

## 2. Architecture Overview

```text
dWeather/
├── pyproject.toml              # uv / Python 3.12+ project config & dependencies
├── config/
│   ├── config.json             # User settings & saved cities (created/updated at runtime)
│   └── .env.example            # API key template
├── data/
│   ├── cache/                  # Cached forecasts
│   └── logs/                   # Active and rotated logs
├── dweather/
│   ├── __init__.py
│   ├── config.py               # JSON config loader/saver + defaults
│   ├── models.py               # Normalized WeatherData, HourlyItem, DailyItem, Alert, City
│   ├── visual_crossing.py      # Visual Crossing API client + response mapper
│   ├── cache.py                # Local JSON/SQLite TTL cache + staleness metadata
│   ├── geo.py                  # IP geolocation (first-run fallback) + city search
│   ├── notifications.py        # Windows toast notifications for severe weather warnings
│   ├── server.py               # FastAPI app + REST API + static/template web UI
│   └── web/                    # Clean HTML/CSS/JS frontend (Dark/Light, SVG/Canvas charts)
├── windows_shell/              # Thin Windows 10 Live Tile + Windows 11 Widget bridge
└── tests/                      # Unit & API/UI tests (pytest, ruff)
```

---

## 3. UX & Screen Flow (Inspired by `SkylineWeather`)

- **Icon-First Design Principle:** Prefer clean, recognizable icons over text labels wherever possible (e.g., wind, sunrise/sunset, humidity, UV, feels-like, pressure, visibility, precipitation, unit/theme/settings controls, alert severity, and weather conditions), paired with a **mouseover/hover tooltip overlay** explaining each icon (plus `aria-label` for accessibility).

1. **Main Dashboard (`/`):**
   - **Left Sidebar:** App title (`dWeather`), city search input, saved cities list (pinned home city + quick switch), bottom controls (`°F / °C` unit toggle, Dark/Light theme toggle, Settings modal).
   - **Alerts Banner (conditional):** Dismissible/expandable severe weather alert bar when active alerts exist.
   - **Hero Current Weather Card:** City name, last-updated badge, weather icon, current temp, condition summary, High/Low, wind speed & direction, sunrise/sunset, feels-like, humidity, UV, visibility, pressure.
   - **Hourly Strip:** Scrollable 24-hour forecast cards (time, icon, temp, precip probability/amount).
   - **10-Day Forecast & Charts:**
     - Left/Top: 10-day daily list (weekday, icon, precip %, min–max range bar).
     - Right/Bottom: Interactive 10-day temperature high/low + precipitation chart.
2. **Settings Modal / Drawer:**
   - Units (Imperial / Metric)
   - Theme (Dark / Light)
   - Alerts & Notifications (enable/disable warning banner, enable/disable closed-browser Windows toast alerts, ignore keywords)
   - Windows Startup & Background Refresh (start server on login, background refresh interval when closed)
   - Cache status & manual refresh / clear cache
3. **Windows 10 Live Tile & Windows 11 Widget:**
   - **Header:** Weather icon (left) + Condition text + `High° / Low° WindDir Speed` (right)
   - **Body:** 5-day compact strip (`Sa`, `Su`, `Mo`, `Tu`, `We`) with icon, high temp, low temp
   - **Footer:** `dWeather`
   - **Click Action:** Opens `http://127.0.0.1:<port>` in the default browser.
