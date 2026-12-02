# dWeather

The local dashboard provides cached weather, saved cities, preferences, background
refresh and optional Windows notifications. An optional Windows 10 companion supplies
a Start-menu Live Tile. Windows 11 widget support is not implemented.

The dashboard requires Python 3.12 or newer and the dependencies declared in
`pyproject.toml`. Building the Windows 10 Live Tile companion additionally
requires the .NET 8 SDK and Windows 10 SDK (including MSIX packaging and signing tools).
These are build dependencies, not requirements for running the current dashboard.
The companion package must be signed with a certificate trusted on the target PC.

Install dependencies with `uv sync --group dev`, run `uv run python -m dweather.server`,
and open http://127.0.0.1:8766. Enter the Visual Crossing key on the welcome screen or in
Settings; it is saved to `config/.env` and takes effect immediately. Alternatively, copy
`config/.env.example` to `config/.env` and set `VISUAL_CROSSING_API_KEY` there before starting. The
server listens on IPv4 and accepts loopback and private LAN clients without a login. The launcher
prints discovered LAN URLs. Anyone on a reachable trusted LAN can view data and change settings,
cities, and the stored API key. Firewall rules may need to allow the selected port on private
networks. Restart it after changing the file or environment externally.

On Windows, `start.bat`, `stop.bat`, and `restart.bat` manage a background server for
the localhost dashboard. `uv run python -m dweather.server` also works, and `stop.bat`
can stop that instance. The stop command requires the per-instance local control token
and will not kill a process merely because it owns the port. `DWEATHER_PORT` overrides
the default 8766; use the same value for each control command. If the port is occupied by
another service, startup fails rather than stopping it. An instance launched through
external `uvicorn` instead of `dweather.server` is not managed by these scripts.

The `config/.env` file is ignored by Git, but the key is stored there as plain text and can be read
by anyone with access to the file. A non-empty file key takes precedence over the process environment;
restart the server after changing the file. The key is not stored in the JSON
configuration or cache. Weather data displayed in the UI credits
[Visual Crossing Weather](https://www.visualcrossing.com/).

When dWeather is reachable over the LAN, trusted LAN clients can use Settings to
reveal the saved API key. The app does not authenticate individual LAN users, and
HTTP connections transmit the key without encryption.

On first load with an API key and no saved cities, IP lookup uses `https://ipapi.co/json/`,
which receives the requester's public IP. It gives an approximation and may fail; manual
location entry is available. City search sends the entered name or postal code and the
requester's IP address to [Open-Meteo geocoding](https://open-meteo.com/en/docs/geocoding-api)
(location data by GeoNames); it does not send the Visual Crossing key. When multiple
locations match, choose one before it is saved. City searches also use ipapi.co to determine
the host country for result ordering; ipapi.co receives the host's public IP. Successful country
lookups are cached for six hours and failures for five minutes. If the lookup fails, results sort
by country and city. Weather requests continue to use Visual Crossing.

The legacy single-location API may ask
Zippopotam.us for a place name. That service receives the ZIP and the requester's IP
address, but not the Visual Crossing key. Its first listed place is used as a display
name and may not be the only community served by the ZIP. If the lookup fails, the
provider's original address is retained; weather coordinates still come from Visual Crossing.
The sidebar shows saved cached readings without requesting other cities' forecasts.
Settings and the API key live in `config/`. Cache, dismissed notices, notification
state, control files, and logs live in `data/`. An explicit `DWEATHER_DATA_DIR`
keeps settings and the API key directly in the selected directory, with logs below `logs/`.
On the first startup after upgrading, dWeather moves eligible files to unused destinations.
It prefers the current `data/` copy. Matching root copies are removed and older versions
with different contents move to the ignored `data/legacy-root/`. Files blocked by another
process are retried on startup. Existing browser dismissals are imported into server-side state the first time
that browser opens the updated app. Dismissals can be restored from the controls beside the city name.

Background refresh and warning notifications run only while the local service is running.
The managed service defaults to exiting after 60 minutes without an ordinary HTTP request when both
background refresh and warning notifications are off. Control-status polling does not
keep it alive; an open dashboard does. Enabling either background feature keeps the
service running while the dashboard is closed and sets idle stop to zero. Turning off the last
background feature sets idle stop to 60 minutes. Otherwise the timeout is configurable in Settings;
zero disables it. Existing settings retain their timeout until changed. If settings cannot be read, it stays running.

### Usage log

`data/logs/usage.log` records backend starts, stops and restarts, dashboard connections, settings
changes, panel resizing and errors. Entries include local timestamps with the UTC offset,
process IDs and full source paths. The launcher and server rotate `usage.log` and the server's
`dweather.log` at 10 MiB or seven days. Compressed copies in `data/logs/` expire after 30 days.
The same files live under `DWEATHER_DATA_DIR` when configured. Browser events can reach the
usage log only after the browser can connect to the backend.

## Error codes and recovery

Errors are shown with a code and a next step. `E_HOST` and `E_ORIGIN` identify an invalid
address or origin; `E_SESSION` means reload the page; `E_CONTROL` means use the supplied
control scripts; `E_KEY_MISSING` means enter and save an API key; `E_INPUT` means check a
setting or request; `E_NOT_FOUND` means choose a
city or refresh cached data; `E_CONFLICT` means reload; `E_CONFIG_NEWER` means update the
app or move the newer settings aside; `E_CONFIG_CORRUPT` means restart to recover settings;
`E_PROVIDER` means check the connection and API key;
`E_CACHE` means refresh the forecast; `E_STORAGE` means check folder access; `E_AUTH`
means check the API key; `E_BACKGROUND` means check the background settings and
connection; `E_BACKGROUND_BUSY` means close the other worker; `E_BACKGROUND_STALE` means
the refresh failed for an unknown reason and saved weather is shown. `E_BACKGROUND_AUTH` means
check the key and provider account; `E_BACKGROUND_KEY_MISSING` means enter a key;
`E_BACKGROUND_RATE_LIMIT` means check provider quota; `E_BACKGROUND_UNREACHABLE` means check
the connection; `E_BACKGROUND_PROVIDER` means the provider returned an error. For those background
refresh failures, saved weather is shown and dWeather retries. `E_BACKGROUND_START` means restart and check for another instance;
`E_CONNECTION` means start or restart the service; `E_RESPONSE` means reload;
`E_LOCATION` means search manually; `E_REQUEST` means retry; `E_LAUNCH` means check the
launcher settings; and `E_GENERAL` means reload and check the log path shown in the message. The
`data/logs/dweather.log` records codes and HTTP status, without API keys. If startup fails,
check that log and run `restart.bat`.

## Tests

Run the fast unit and API checks with `python -m pytest`. Hidden process and headless
browser integration checks are opt-in: `python -m pytest -o addopts= -m integration`.
The browser check uses local Chrome when available and isolated data on a spare port.
Start on login is an opt-in per-user Windows Run entry and uses `pythonw.exe` so it does
not open a console. The worker checks the home-city forecast using the configured cache
interval and remembers sent alerts in `alert-state.json`. Warnings are not sent from stale
data; a background error is shown in the dashboard. Visual Crossing supplies weather
alerts without a standardized severity field, so notifications can include watches and
advisories as well as warnings; ignored keywords apply. Windows notification settings and
the operating system can suppress delivery. The Windows 10 Start tile integration is
under test; Windows 11 Widget support remains planned. Pinning is through Windows Start.

Run the unit tests with `python -m unittest discover -s tests -v`, and lint with
`ruff check dweather tests`.

## Project documentation

- [Application spec](docs/SPEC.md)
- [Windows integration](docs/WINDOWS_INTEGRATION.md)
- [Windows Live Tile spec](docs/LIVE_TILE_SPEC.md)
