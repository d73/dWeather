let dismissalPath = null;
let currentArtwork = null;
let artworkGeneration = 0;
const artworkLoads = new Map();

function storageError(message) {
  const action = dismissalPath ? `Check access to ${dismissalPath}, then retry.` : "Restart dWeather and try again.";
  return `${message}. ${action} (E_STORAGE)`;
}

const $ = (id) => document.getElementById(id);
let lastWeatherResult = null, lastWeatherCity = null;
let config,
  selected = null,
  configDismissed = false,
  sessionToken = "",
  serverSupportsSession = false;
const boundForecastStrips = new WeakSet();
function bindForecastStrip(strip) {
  if (boundForecastStrips.has(strip)) return;
  boundForecastStrips.add(strip);
  let dragStart = null;
  strip.addEventListener("pointerdown", (event) => {
    if (!strip.classList.contains("hours") || event.pointerType !== "mouse" || event.button !== 0) return;
    dragStart = {
      x: event.clientX,
      scroll: strip.scrollLeft,
      id: event.pointerId,
    };
    strip.setPointerCapture(event.pointerId);
    strip.classList.add("dragging");
  });
  strip.addEventListener("pointermove", (event) => {
    if (dragStart && event.pointerId === dragStart.id)
      strip.scrollLeft = dragStart.scroll - (event.clientX - dragStart.x);
  });
  function endDrag(event) {
    if (!dragStart || event.pointerId !== dragStart.id) return;
    dragStart = null;
    strip.classList.remove("dragging");
  }
  strip.addEventListener("pointerup", endDrag);
  strip.addEventListener("pointercancel", endDrag);
  strip.addEventListener("lostpointercapture", endDrag);
  strip.addEventListener("keydown", (event) => {
    if (!strip.classList.contains("hours") || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
    event.preventDefault();
    strip.scrollBy({
      left: event.key === "ArrowRight" ? 160 : -160,
      behavior: "auto",
    });
  });
}
const icon = (name) =>
  ({
    "clear-day": "☀️",
    "clear-night": "🌙",
    rain: "🌧️",
    snow: "🌨️",
    sleet: "🌨️",
    wind: "💨",
    fog: "🌫️",
    cloudy: "☁️",
    "partly-cloudy-day": "🌤️",
    "partly-cloudy-night": "🌙",
    "showers-day": "🌦️",
    "showers-night": "🌧️",
    "thunder-rain": "⛈️",
    "thunder-showers-day": "⛈️",
    "thunder-showers-night": "⛈️",
    "snow-showers-day": "🌨️",
    "snow-showers-night": "🌨️",
    hail: "🌨️",
    thunder: "⛈️",
  })[name] || "☁️";
const display = (n, suffix = "") =>
  n == null ? "—" : `${Math.round(n)}${suffix}`;
function element(tag, text, cls, title) {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text;
  if (cls) e.className = cls;
  if (title) {
    e.title = title;
    e.setAttribute("aria-label", title);
  }
  return e;
}
let savedLabelSource = null;
let savedLabels = new Map();
function rebuildSavedCityLabels() {
  const cities = config?.cities || [];
  const labels = cityChoiceNames(cities);
  savedLabels = new Map(cities.map((city, index) => [city.id, labels[index]]));
  savedLabelSource = cities;
}
function savedCityName(city) {
  if (!city) return "";
  if (savedLabelSource !== config?.cities) rebuildSavedCityLabels();
  return savedLabels.get(city.id) ?? cityDisplayName(city.name);
}
function apiError(data) {
  return [
    data.detail || "Request failed.",
    data.action || "Try again.",
    data.code ? `(${data.code})` : "(E_REQUEST)",
  ].join(" ");
}
function cachedNoticeKey(city, warning) {
  const code =
    warning?.match(/\((E_[A-Z_]+)\)/)?.[1] ||
    (warning ? "E_PROVIDER" : "STALE");
  return JSON.stringify([city, "cached-weather", code]);
}
let connectionLost = false;
async function safeFetch(path, options) {
  try {
    const response = await fetch(path, options);
    if (connectionLost) {
      connectionLost = false;
      window.dweatherUsage.record("ui.reconnected", path.split("?")[0]);
    }
    void window.dweatherUsage.flush();
    return response;
  } catch (error) {
    if (!connectionLost) window.dweatherUsage.record("ui.error", `${path.split("?")[0]}: ${error.stack || error}`);
    connectionLost = true;
    throw Error(
      "dWeather could not be reached. Start or restart the service, then reload. (E_CONNECTION)",
    );
  }
}
async function api(path, body) {
  const response = await safeFetch(
    path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-dWeather-Session": sessionToken,
          },
          body: JSON.stringify(body),
        },
  );
  let data;
  try {
    data = await response.json();
  } catch (error) {
    window.dweatherUsage.record("ui.error", `${path.split("?")[0]}: ${error.name}; invalid JSON (HTTP ${response.status})`);
    throw Error(
      "dWeather returned an unreadable response. Reload and try again. (E_RESPONSE)",
    );
  }
  if (!response.ok) throw Error(apiError(data));
  return data;
}
const dismissedNoticesKey = "dweather-dismissed-cached-notices";
const noticeExpiriesKey = "dweather-dismissed-notice-expiries";
let dismissedNotices = new Set();
let noticeExpiries = {};
try {
  const saved = JSON.parse(localStorage.getItem(dismissedNoticesKey) || "[]");
  if (Array.isArray(saved))
    dismissedNotices = new Set(
      saved.filter((item) => typeof item === "string"),
    );
  const expiries = JSON.parse(localStorage.getItem(noticeExpiriesKey) || "{}");
  if (expiries && typeof expiries === "object" && !Array.isArray(expiries)) noticeExpiries = expiries;
} catch {
  /* Dismissals remain available for this page session. */
}
let noticeTimer = null,
  lastDismissibleNotice = null,
  configNoticeKey = null,
  configNoticeTimer = null;
async function persistDismissal(action, kind, city, key, endEpoch = null) {
  if (!serverSupportsSession) {
    if (kind === "notice") {
      if (action === "dismiss") {
        if (!dismissedNotices.has(key)) noticeExpiries[key] = config?.hidden_notice_seconds > 0 ? Date.now() / 1000 + config.hidden_notice_seconds : null;
        dismissedNotices.add(key);
      } else { dismissedNotices.delete(key); delete noticeExpiries[key]; }
      localStorage.setItem(
        dismissedNoticesKey,
        JSON.stringify([...dismissedNotices]),
      );
      localStorage.setItem(noticeExpiriesKey, JSON.stringify(noticeExpiries));
    } else {
      const values = dismissedAlerts.get(city) || new Set();
      if (action === "dismiss") values.add(key);
      else if (key) values.delete(key);
      else values.clear();
      dismissedAlerts.set(city, values);
      localStorage.setItem(
        DISMISSED_KEY,
        JSON.stringify(
          Object.fromEntries(
            [...dismissedAlerts].map(([id, items]) => [id, [...items]]),
          ),
        ),
      );
    }
    return;
  }
  const state = await api("/api/dismissals", {
    action,
    kind,
    city: city || "",
    key: key || "",
    end_epoch: endEpoch,
  });
  dismissedNotices = new Set(state.notices);
  noticeExpiries = state.notice_expiries || {};
  dismissedAlerts = new Map(
    Object.entries(state.alerts).map(([id, keys]) => [id, new Set(keys)]),
  );
}
function notice(
  message,
  dismissible = false,
  dismissalKey = null,
  autoAllowed = true,
) {
  if (message && !dismissible && !message.startsWith("Looking up")) {
    const code = message.match(/\((E_[A-Z_]+)\)/)?.[1] || "E_GENERAL";
    dismissible = true;
    dismissalKey = `general:${code}:${selected || "global"}`;
    autoAllowed = false;
  }
  clearTimeout(noticeTimer);
  const box = $("notice");
  box.replaceChildren();
  if (dismissible && dismissalKey)
    lastDismissibleNotice = { message, key: dismissalKey, autoAllowed };
  if (!message || (dismissalKey && dismissedNotices.has(dismissalKey))) {
    updateNoticeRestore();
    return;
  }
  box.append(element("span", message));
  setWarningOpen(true);
  if (dismissible) {
    const close = element(
      "button",
      "✕",
      "notice-dismiss",
      dismissalKey?.includes("cached-weather")
        ? "Dismiss cached weather notice"
        : "Dismiss notice",
    );
    close.type = "button";
    close.onclick = async () => {
      try {
        if (dismissalKey && !dismissalKey.startsWith("general:E_STORAGE:"))
          await persistDismissal("dismiss", "notice", "", dismissalKey);
        notice("");
        updateNoticeRestore();
      } catch {
        notice(
          storageError("Could not save dismissal"),
        );
      }
    };
    box.append(close);
    if (autoAllowed && config?.auto_dismiss_seconds > 0)
      noticeTimer = setTimeout(
        () => close.click(),
        config.auto_dismiss_seconds * 1000,
      );
  }
  updateNoticeRestore();
}
async function reloadConfig(preloaded) {
  config = preloaded || (await api("/api/config"));
  if (!serverSupportsSession) {
    for (const key of dismissedNotices) {
      if (config.hidden_notice_seconds === 0) noticeExpiries[key] = Date.now() / 1000;
      else if (noticeExpiries[key] == null) noticeExpiries[key] = Date.now() / 1000 + config.hidden_notice_seconds;
    }
    try { localStorage.setItem(noticeExpiriesKey, JSON.stringify(noticeExpiries)); } catch { /* Keep this session's state. */ }
  }
  applyWeatherTheme();
  $("weather-background-group").hidden = !("weather_background" in config);
  renderArtwork();
  syncUtilityDock();
  $("key-note").textContent = config.api_key_set
    ? ""
    : "Enter your Visual Crossing API key to get started.";
  updateKeyStatus();
  const backup = config.config_notice?.match(
    /config\.json\.(?:bad|premigration)(?:\.\d+)?/,
  );
  configNoticeKey = backup
    ? `config:${backup[0]}`
    : config.config_notice
      ? "config:invalid"
      : null;
  clearTimeout(configNoticeTimer);
  if (
    config.config_notice &&
    !configDismissed &&
    !dismissedNotices.has(configNoticeKey)
  ) {
    $("config-message").textContent = config.config_notice;
    $("config-warning").hidden = false;
    setWarningOpen(true);
    if (
      config.auto_dismiss_seconds > 0 &&
      !config.config_notice.includes("E_CONFIG_CORRUPT")
    )
      configNoticeTimer = setTimeout(
        () => $("dismiss-config").click(),
        config.auto_dismiss_seconds * 1000,
      );
  } else $("config-warning").hidden = true;
  updateNoticeRestore();
  renderCities();
  if (!preloaded) refreshCityReadings();
}
$("dismiss-config").onclick = async () => {
  try {
    if (configNoticeKey)
      await persistDismissal("dismiss", "notice", "", configNoticeKey);
    configDismissed = true;
    $("config-warning").hidden = true;
    updateNoticeRestore();
  } catch {
    notice(
      storageError("Could not save notice dismissal"),
    );
  }
};
function chooseCity(candidates) {
  return new Promise((resolve) => {
    const dialog = element("dialog", null, "confirm-dialog city-choice");
    const heading = element("h2", "Choose a location");
    heading.id = "city-choice-title";
    dialog.setAttribute("aria-labelledby", heading.id);
    const list = element("div", null, "city-choice-list");
    let choice = null;
    const choiceNames = cityChoiceNames(candidates);
    for (const [index, candidate] of candidates.entries()) {
      const button = element("button", choiceNames[index]);
      button.type = "button";
      button.onclick = () => { choice = candidate.id; dialog.close(); };
      list.append(button);
    }
    list.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      const buttons = [...list.querySelectorAll("button")];
      const current = buttons.indexOf(document.activeElement);
      if (current < 0) return;
      event.preventDefault();
      buttons[Math.max(0, Math.min(buttons.length - 1, current + (event.key === "ArrowDown" ? 1 : -1)))].focus();
    });
    const cancel = element("button", "Cancel");
    cancel.type = "button";
    cancel.onclick = () => dialog.close();
    dialog.append(heading, list, cancel);
    dialog.addEventListener("close", () => { dialog.remove(); resolve(choice); }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
    list.querySelector("button")?.focus();
  });
}
async function addCity(query) {
  notice("Looking up city…");
  const lookupNotice = $("notice").firstElementChild;
  const { results } = await api("/api/city-search", { query });
  if (!results.length) throw Error("No matching locations. Try another search.");
  const id = results.length === 1 ? results[0].id : await chooseCity(results);
  if (id === null) {
    if ($("notice").firstElementChild === lookupNotice) notice("");
    $("query").value = "";
    return false;
  }
  const city = await api("/api/cities/choose", { id });
  await reloadConfig();
  selected = city.id;
  applyArtwork(null);
  if (serverSupportsSession) {
    await api("/api/settings", { selected_city: city.id });
    config.selected_city = city.id;
  }
  renderCities();
  await loadWeather();
  return true;
}
$("search").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const button = e.submitter || e.currentTarget.querySelector("button");
    button.disabled = true;
    try {
      if (await addCity($("query").value.trim())) $("query").value = "";
    } finally {
      button.disabled = false;
    }
  } catch (err) {
    notice(err.message);
  }
};
async function locate() {
  notice("Looking up approximate location with ipapi.co…");
  const city = await api("/api/location", {});
  if (!city)
    throw Error("Could not guess your city. Search for it above. (E_LOCATION)");
  await reloadConfig();
  selected = city.id;
  applyArtwork(null);
  renderCities();
  await loadWeather();
}
$("locate").onclick = () => locate().catch((err) => notice(err.message));
async function saveSettings(values) {
  await api("/api/settings", values);
  await reloadConfig();
  if (config.cities.length) await loadWeather();
}
function keyControl(prefix) {
  const group = element("div", null, "key-control");
  const label = element(
    "label",
    null,
    null,
    "Stored in config/secrets/.env, or secrets/.env under DWEATHER_DATA_DIR",
  );
  label.htmlFor = `${prefix}-key`;
  label.textContent = "Visual Crossing API key";
  const row = element("div", null, "key-row");
  const input = element("input");
  input.id = `${prefix}-key`;
  input.type = "password";
  input.placeholder = "API key";
  input.autocomplete = "off";
  input.spellcheck = false;
  const toggle = element("button", "◉", null, "Show API key");
  if (prefix === "settings") {
    toggle.textContent = "";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z");
    const circle = document.createElementNS(svg.namespaceURI, "circle");
    circle.setAttribute("cx", "12"); circle.setAttribute("cy", "12"); circle.setAttribute("r", "3");
    svg.append(path, circle); toggle.append(svg);
  }
  toggle.type = "button";
  let revealRevision = 0, revealPending = false, showingSavedKey = false;
  const updateToggle = () => {
    toggle.title = input.type === "password" ? "Show API key" : "Hide API key";
    toggle.setAttribute("aria-label", toggle.title);
  };
  const resetKey = () => {
    revealRevision++;
    revealPending = false;
    showingSavedKey = false;
    input.value = "";
    input.type = "password";
    updateToggle();
  };
  group.clearKey = resetKey;
  input.addEventListener("input", () => { revealRevision++; revealPending = false; showingSavedKey = false; });
  if (prefix === "settings") $("settings").addEventListener("close", resetKey);
  toggle.onclick = async () => {
    if (revealPending) { revealRevision++; revealPending = false; return; }
    if (input.type === "text") {
      input.type = "password";
      if (showingSavedKey) { input.value = ""; showingSavedKey = false; }
      updateToggle();
      return;
    }
    if (!input.value && prefix === "settings" && config?.api_key_set) {
      const revision = ++revealRevision;
      revealPending = true;
      try {
        const result = await api("/api/key/reveal", {});
        if (revision !== revealRevision || !$("settings").open || input.value) return;
        input.value = result.key;
        showingSavedKey = true;
      } catch (e) {
        if (revision === revealRevision) status.textContent = e.message;
        return;
      } finally {
        if (revision === revealRevision) revealPending = false;
      }
    }
    input.type = "text";
    updateToggle();
  };
  const save = element("button", "✓", null, "Save API key");
  if (prefix === "settings") {
    save.textContent = "";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", "M5 12l4 4L19 6"); svg.append(path); save.append(svg);
  }
  save.type = "button";
  const status = element("small", "", null);
  status.id = `${prefix}-key-status`;
  status.setAttribute("role", "status");
  input.setAttribute("aria-describedby", status.id);
  save.onclick = async () => {
    try {
      save.disabled = true;
      revealRevision++;
      revealPending = false;
      keyVerifyRevision++;
      await api("/api/key", { key: input.value });
      resetKey();
      await reloadConfig();
      await verifyKeyStatus();
      if (prefix === "welcome" && !config.cities.length) {
        try {
          await locate();
        } catch {
          notice("Key saved. Search for your city above.");
        }
      } else if (config.cities.length) await loadWeather();
    } catch (e) {
      status.textContent = e.message;
    } finally {
      save.disabled = false;
    }
  };
  row.append(input, toggle, save);
  group.append(label, row, status);
  return group;
}
let keyVerifyRevision = 0;
function updateKeyStatus() {
  if (!config) return;
  $("welcome-key-control").hidden = config.api_key_set;
  const state = config.api_key_status || (config.api_key_set ? "unverified" : "missing");
  const required = state === "missing" || state === "rejected";
  $("settings-key").placeholder = state === "valid" && config.api_key_set ? "••••••••" : "API key";
  $("settings-key-dot").dataset.state = state;
  $("settings-key-status").textContent = state === "valid" ? "✓ Valid key detected"
    : state === "rejected" ? "Required · Key or account rejected"
    : state === "missing" ? "Required · Enter a valid API key"
    : "Key saved · validation unavailable";
  $("settings-key-status").dataset.state = state;
  $("settings-key").setAttribute("aria-invalid", String(required));
  $("settings-key").closest(".key-row").classList.toggle("key-required", required);
}
async function verifyKeyStatus() {
  const revision = ++keyVerifyRevision;
  if (!config?.api_key_set) { updateKeyStatus(); return; }
  $("settings-key-status").textContent = "Checking key…";
  try {
    const result = await api("/api/key/verify", {});
    if (revision !== keyVerifyRevision) return;
    config.api_key_status = result.status;
  } catch {
    if (revision !== keyVerifyRevision) return;
    config.api_key_status = "unverified";
  }
  updateKeyStatus();
}
async function refreshKeyStatus() {
  const revision = ++keyVerifyRevision;
  try {
    const latest = await api("/api/config");
    if (revision !== keyVerifyRevision) return;
    config.api_key_set = latest.api_key_set;
    config.api_key_status = latest.api_key_status || (latest.api_key_set ? "unverified" : "missing");
    updateKeyStatus();
    if (config.api_key_status === "unverified") await verifyKeyStatus();
  } catch {
    if (revision !== keyVerifyRevision) return;
    config.api_key_status = config.api_key_set ? "unverified" : "missing";
    updateKeyStatus();
  }
}
const welcomeKey = keyControl("welcome");
welcomeKey.id = "welcome-key-control";
$("key-note").before(welcomeKey);
const settingsKey = keyControl("settings");
$("settings-key-slot").append(settingsKey);
function syncUtilityDock() {
  for (const button of document.querySelectorAll("[data-dock-units]"))
    button.setAttribute("aria-pressed", String(button.dataset.dockUnits === config.units));
  for (const button of document.querySelectorAll("[data-dock-theme]"))
    button.setAttribute("aria-pressed", String(button.dataset.dockTheme === config.theme));
}
for (const button of document.querySelectorAll("[data-dock-units], [data-dock-theme]")) {
  button.addEventListener("click", () => {
    const key = button.hasAttribute("data-dock-units") ? "units" : "theme";
    const value = key === "units" ? button.dataset.dockUnits : button.dataset.dockTheme;
    if (value !== config[key]) saveSettings({ [key]: value }).catch((e) => notice(e.message));
  });
}
const settingsDialog = $("settings");
const settingsTabs = [...settingsDialog.querySelectorAll('[role="tab"]')];
function selectSettingsTab(tab, focus = false) {
  for (const item of settingsTabs) {
    const active = item === tab;
    item.setAttribute("aria-selected", String(active));
    item.tabIndex = active ? 0 : -1;
    $(item.getAttribute("aria-controls")).hidden = !active;
  }
  if (focus) tab.focus();
}
for (const tab of settingsTabs) {
  tab.addEventListener("click", () => selectSettingsTab(tab));
  tab.addEventListener("keydown", (event) => {
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const index = settingsTabs.indexOf(tab);
    const next = event.key === "Home" ? 0 : event.key === "End" ? settingsTabs.length - 1 :
      (index + (event.key === "ArrowDown" ? 1 : -1) + settingsTabs.length) % settingsTabs.length;
    selectSettingsTab(settingsTabs[next], true);
  });
}
const settingElements = {
  home_city: "home-city", show_warnings: "show-warnings", ignore_warning_words: "ignore-words",
  refresh_minutes: "refresh-minutes", idle_shutdown_minutes: "idle-minutes",
  auto_dismiss_seconds: "auto-dismiss-seconds", hidden_notice_seconds: "hidden-notice-seconds", warning_notifications: "warning-notifications",
  background_refresh: "background-refresh", start_on_login: "start-on-login",
};
const segmentKeys = ["units", "theme", "weather_background", "clock_format"];
function clockOptions(mode = config?.clock_format) {
  return mode === "12h" ? { hourCycle: "h12" } : mode === "24h" ? { hourCycle: "h23" } : {};
}
function formatWallTime(value, hourOnly = false) {
  const match = /(?:^|T)(\d{2}):(\d{2})/.exec(value || "");
  if (!match || Number(match[1]) > 23 || Number(match[2]) > 59) return "—";
  const date = new Date(Date.UTC(2000, 0, 1, Number(match[1]), Number(match[2])));
  const options = { hour: "numeric", timeZone: "UTC", ...clockOptions() };
  if (!hourOnly) options.minute = "2-digit";
  const formatter = new Intl.DateTimeFormat(undefined, options);
  if (!hourOnly) return formatter.format(date);
  if (["h23", "h24"].includes(formatter.resolvedOptions().hourCycle)) return `${match[1]}00h`;
  const parts = formatter.formatToParts(date);
  const hasDayPeriod = parts.some((part) => part.type === "dayPeriod");
  return parts.map((part) => {
    if (part.type === "dayPeriod") return part.value.toLocaleLowerCase();
    if (hasDayPeriod && part.type === "literal" && /^\s+$/.test(part.value)) return "";
    return part.value;
  }).join("");
}
function updateClockPreview(mode = config?.clock_format) {
  const options = { hour: "numeric", minute: "2-digit", ...clockOptions(mode) };
  $("clock-format-preview").textContent = `Preview: ${new Intl.DateTimeFormat(undefined, options).format(new Date())}`;
}
function showSavedSetting(key) {
  const value = config[key];
  if (segmentKeys.includes(key)) {
    for (const input of settingsDialog.querySelectorAll(`input[name="${key}"]`)) input.checked = input.value === value;
    return;
  }
  const input = $(settingElements[key]);
  if (!input) return;
  if (input.type === "checkbox") input.checked = !!value;
  else input.value = Array.isArray(value) ? value.join(", ") : value ?? "";
}
function updateIdleAvailability() {
  $("idle-minutes").disabled = config.background_refresh || config.warning_notifications;
}
function settingsStatus(text, state) {
  const status = $("settings-status");
  status.textContent = text;
  status.dataset.state = state;
}
function positionSettingsDialog() {
  const measure = settingsDialog.cloneNode(true);
  measure.removeAttribute("id");
  measure.removeAttribute("open");
  const keyInput = measure.querySelector("#settings-key");
  if (keyInput) keyInput.value = "";
  const grid = measure.querySelector(".settings-grid");
  if (!grid) return;
  grid.style.minHeight = "";
  for (const input of measure.querySelectorAll('input[type="radio"][name]')) input.name = `measure-${input.name}`;
  for (const element of measure.querySelectorAll("[id]")) element.removeAttribute("id");
  measure.style.cssText = "position:fixed;top:0;left:0;right:auto;bottom:auto;margin:0;visibility:hidden;max-height:none;overflow:visible";
  document.body.append(measure);
  let maxHeight = 0, maxGridHeight = 0;
  try {
    measure.show();
    const panels = [...measure.querySelectorAll('[role="tabpanel"]')];
    for (const panel of panels) {
      for (const item of panels) item.hidden = item !== panel;
      maxHeight = Math.max(maxHeight, measure.getBoundingClientRect().height);
      maxGridHeight = Math.max(maxGridHeight, grid.getBoundingClientRect().height);
    }
  } finally {
    measure.remove();
  }
  const available = Math.max(0, window.innerHeight - 16);
  const targetHeight = Math.min(maxHeight, available);
  const gridHeight = Math.max(0, Math.min(maxGridHeight, targetHeight - (maxHeight - maxGridHeight)));
  settingsDialog.querySelector(".settings-grid").style.minHeight = `${gridHeight}px`;
  const top = Math.max(8, (window.innerHeight - targetHeight) / 2);
  settingsDialog.style.top = `${top}px`;
  settingsDialog.style.height = `${targetHeight}px`;
  settingsDialog.style.maxHeight = `calc(100vh - ${top + 8}px)`;
}
window.addEventListener("resize", () => { if (settingsDialog.open) positionSettingsDialog(); });
$("settings-open").onclick = () => {
  selectSettingsTab(settingsTabs[0]);
  const error = [...settingFailures.values()].at(-1);
  $("settings-error").textContent = error || "";
  $("settings-error").hidden = !error;
  settingsStatus(pendingSettings ? "Saving…" : error ? "Save failed" : "", pendingSettings ? "saving" : error ? "error" : "saved");
  $("home-city").replaceChildren(...config.cities.map((c) => {
    const option = element("option", savedCityName(c));
    option.value = c.id;
    return option;
  }));
  for (const key of [...segmentKeys, ...Object.keys(settingElements)]) showSavedSetting(key);
  updateClockPreview();
  updateIdleAvailability();
  positionSettingsDialog();
  settingsDialog.showModal();
  void refreshKeyStatus();
};
$("settings-close").onclick = () => { settingsKey.clearKey(); settingsDialog.close(); };
settingsDialog.addEventListener("cancel", () => settingsKey.clearKey());
settingsDialog.addEventListener("click", (event) => {
  if (event.target !== settingsDialog) return;
  const rect = settingsDialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) { settingsKey.clearKey(); settingsDialog.close(); }
});
let settingsSaveQueue = Promise.resolve();
const settingRevision = {};
let pendingSettings = 0;
const settingFailures = new Map();
function queueSetting(key, value, valid) {
  const revision = settingRevision[key] = (settingRevision[key] || 0) + 1;
  const changesBackground = key === "background_refresh" || key === "warning_notifications";
  const idleRevision = settingRevision.idle_shutdown_minutes;
  pendingSettings++;
  settingsStatus("Saving…", "saving");
  settingsSaveQueue = settingsSaveQueue.then(async () => {
    try {
      if (!valid) throw Error("Check the setting value and try again. (E_INPUT)");
      const wasBackground = config.background_refresh || config.warning_notifications;
      const isBackground = changesBackground
        ? value || config[key === "background_refresh" ? "warning_notifications" : "background_refresh"]
        : wasBackground;
      const fallbackIdle = changesBackground && isBackground ? 0 : changesBackground && wasBackground ? 60 : value;
      const payload = changesBackground && (isBackground || wasBackground)
        ? { [key]: value, idle_shutdown_minutes: fallbackIdle } : { [key]: value };
      const result = await api("/api/settings", payload);
      config[key] = value;
      if (key === "home_city" && value) {
        config.cities = [...config.cities.filter((city) => city.id === value), ...config.cities.filter((city) => city.id !== value)];
        renderCities();
      }
      if (key === "units" || key === "theme") syncUtilityDock();
      if (changesBackground || key === "idle_shutdown_minutes") {
        config.idle_shutdown_minutes = result.idle_shutdown_minutes ?? fallbackIdle;
        if (settingRevision.idle_shutdown_minutes === idleRevision) showSavedSetting("idle_shutdown_minutes");
        updateIdleAvailability();
      }
      if (settingRevision[key] === revision) showSavedSetting(key);
      settingFailures.delete(key);
      if (key === "theme") applyWeatherTheme();
      if (key === "clock_format") {
        if (settingRevision[key] === revision) updateClockPreview();
        if (lastWeatherResult && lastWeatherCity === selected) renderWeather(lastWeatherResult);
      }
      if (key === "weather_background") renderArtwork();
      if (key === "show_warnings" || key === "auto_dismiss_seconds") renderAlerts(currentAlerts, selected);
      if (key === "auto_dismiss_seconds") {
        clearTimeout(configNoticeTimer);
        if (!$("config-warning").hidden && value > 0 && !config.config_notice?.includes("E_CONFIG_CORRUPT"))
          configNoticeTimer = setTimeout(() => $("dismiss-config").click(), value * 1000);
        if (lastDismissibleNotice && $("notice").childElementCount && lastDismissibleNotice.autoAllowed)
          notice(lastDismissibleNotice.message, true, lastDismissibleNotice.key, true);
      }
      if (key === "units" && selected) await loadWeather();
    } catch (error) {
      if (settingRevision[key] === revision) showSavedSetting(key);
      if (key === "clock_format" && settingRevision[key] === revision) updateClockPreview();
      settingFailures.set(key, error.message);
    } finally {
      pendingSettings--;
      const error = [...settingFailures.values()].at(-1);
      $("settings-error").textContent = error || "";
      $("settings-error").hidden = !error;
      settingsStatus(pendingSettings ? "Saving…" : error ? "Save failed" : "", pendingSettings ? "saving" : error ? "error" : "saved");
    }
  });
}
settingsDialog.addEventListener("change", (event) => {
  const input = event.target;
  const key = segmentKeys.includes(input.name) ? input.name : Object.keys(settingElements).find((name) => settingElements[name] === input.id);
  if (!key || (input.type === "radio" && !input.checked)) return;
  if (key === "clock_format") updateClockPreview(input.value);
  let value = input.type === "checkbox" ? input.checked : input.type === "number" ? Number(input.value) : input.value;
  if (key === "home_city") value = value || null;
  if (key === "ignore_warning_words") value = value.split(",").map((word) => word.trim()).filter(Boolean);
  queueSetting(key, value, input.checkValidity());
});
function confirmDestructive(title, description, confirmText) {
  return new Promise((resolve) => {
    const dialog = element("dialog", null, "confirm-dialog");
    const heading = element("h2", title);
    const body = element("p", description);
    const actions = element("div", null, "dialog-actions");
    const cancel = element("button", "Cancel");
    const confirm = element("button", confirmText, "button-danger");
    cancel.type = confirm.type = "button";
    cancel.onclick = () => dialog.close("cancel");
    confirm.onclick = () => dialog.close("confirm");
    actions.append(cancel, confirm);
    dialog.append(heading, body, actions);
    dialog.addEventListener(
      "close",
      () => {
        const accepted = dialog.returnValue === "confirm";
        dialog.remove();
        resolve(accepted);
      },
      { once: true },
    );
    document.body.append(dialog);
    dialog.showModal();
    cancel.focus();
  });
}
$("clear-cache").onclick = async () => {
  if (
    !(await confirmDestructive(
      "Clear cached weather?",
      "Saved weather data will be removed, and panel sizes and divider positions will reset on this device. Saved cities, settings, and the API key are kept.",
      "Clear cache",
    ))
  )
    return;
  try {
    await api("/api/cache/clear", {});
    try {
      for (let i = localStorage.length - 1; i >= 0; i--) {
        const key = localStorage.key(i);
        if (key === "dweather-sidebar-width" || key?.startsWith("dweather-panel-resize:"))
          localStorage.removeItem(key);
      }
    } catch {
      throw Error("Weather cache was cleared, but saved layout sizes could not be reset on this device.");
    }
    location.reload();
  } catch (e) {
    notice(e.message);
  }
};
function updateRelativeTime() {
  const target = $("updated");
  const epoch = Number(target.dataset.epoch);
  if (!Number.isFinite(epoch) || !target.dataset.epoch) return;
  const minutes = Math.max(0, Math.floor((Date.now() - epoch * 1000) / 60000));
  const age = minutes < 1 ? "just now" : minutes < 60 ? `${minutes}m ago` : minutes < 1440 ? `${Math.floor(minutes / 60)}h ago` : `${Math.floor(minutes / 1440)}d ago`;
  target.textContent = `Updated ${age}${target.dataset.stale === "true" ? " · stale" : ""}`;
}
setInterval(updateRelativeTime, 60000);
async function loadWeather(force = false, showDelayed = false) {
  const cityId = selected,
    units = config.units;
  if (cityId !== lastWeatherCity) window.sunSky.render(null, units, false);
  const timer = showDelayed
    ? setTimeout(() => {
        if (cityId === selected) { delete $("updated").dataset.epoch; $("updated").textContent = "Loading forecast…"; }
      }, 250)
    : null;
  try {
    const result = serverSupportsSession
      ? await api(`/api/weather/${encodeURIComponent(cityId)}/refresh`, {
          force,
        })
      : await api(
          `/api/weather/${encodeURIComponent(cityId)}${force ? "?force=true" : ""}`,
        );
    if (units !== config.units) return;
    cityReadings.set(cityId, {
      current: result.weather.current,
      timezone: result.weather.timezone,
      stale: result.stale,
      units,
    });
    renderCities();
    if (cityId !== selected) return;
    renderWeather(result);
    const warning = result.error || "weather data may be out of date";
    notice(
      result.stale ? `Showing cached data: ${warning}` : "",
      result.stale,
      result.stale ? cachedNoticeKey(cityId, result.error) : null,
      !result.error,
    );
  } catch (err) {
    if (cityId === selected) {
      if (showDelayed) $("updated").textContent = "";
      notice(err.message);
    }
  } finally {
    if (timer) clearTimeout(timer);
  }
}
$("refresh").onclick = () => loadWeather(true);
function applyArtwork(plan) {
  currentArtwork = plan;
  renderArtwork();
}
function renderArtwork() {
  const generation = ++artworkGeneration;
  const hero = document.querySelector(".hero"), body = document.body;
  for (const node of [hero, body]) {
    node.style.backgroundImage = "";
    node.classList.remove("weather-art");
  }
  body.classList.remove("weather-page");
  const mode = config?.weather_background || "cards";
  if (!selected || mode === "off" || !currentArtwork) return;
  const layers = [...(currentArtwork.overlays || [])].reverse().concat(currentArtwork.sky);
  if (!layers.length || !layers.every((name) => typeof name === "string" && /^[a-z-]+$/.test(name))) return;
  const urls = layers.map((name) => `/static/weather-art/${name}.png`);
  const checks = urls.map((url) => {
    if (!artworkLoads.has(url)) {
      artworkLoads.set(url, new Promise((resolve) => {
        const image = new Image();
        image.onload = () => resolve(true);
        image.onerror = () => {
          artworkLoads.delete(url);
          resolve(false);
        };
        image.src = url;
      }));
    }
    return artworkLoads.get(url);
  });
  Promise.all(checks).then((available) => {
    if (generation !== artworkGeneration || !available.every(Boolean)) return;
    const art = urls.map((url) => `url('${url}')`).join(",");
    const card = `linear-gradient(90deg,rgba(0,0,0,.62) 0%,rgba(0,0,0,.62) 45%,rgba(0,0,0,.58) 100%),${art}`;
    if (mode === "cards") {
      hero.style.backgroundImage = card;
      hero.classList.add("weather-art");
    } else if (mode === "page") {
      body.style.backgroundImage = `linear-gradient(var(--weather-scrim),var(--weather-scrim)),${art}`;
      body.classList.add("weather-page");
    }
  });
}
function forecastLabel(reading, interval, index, markToday = false) {
  if (interval === "hourly") return formatWallTime(reading.time, true);
  if (markToday && index === 0) return "Today";
  return new Date(`${reading.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "short" });
}

function forecastField(reading, field, interval, index) {
  if (field === "date" || field === "time") {
    return element("span", forecastLabel(reading, interval, index, true), field === "time" ? "hour-time" : null);
  }
  if (field === "icon") {
    const label = reading.icon || "Weather";
    if (interval === "daily") return element("span", icon(reading.icon), null, label);
    const condition = element("span", icon(reading.icon));
    condition.setAttribute("aria-label", label.replaceAll("-", " "));
    return condition;
  }
  if (field === "precipitation_probability") {
    const value = display(reading[field], "%");
    const precipitation = element("small", "💧 " + value);
    precipitation.setAttribute("aria-label", "Precipitation probability " + value);
    return precipitation;
  }
  return element("strong", display(reading[field], "°"));
}

function renderForecastCards(target, readings, interval, fields) {
  readings.forEach((reading, index) => {
    const card = element("div", null, "hour");
    card.append(...fields.map(field => forecastField(reading, field, interval, index)));
    target.append(card);
  });
}

function renderForecastBars(target, readings, interval, fields) {
  const show = field => fields.includes(field);
  const hourly = interval === "hourly";
  const measures = (hourly ? ["temperature"] : ["low", "high"]).filter(show);
  const precipitationOnly = !measures.length && show("precipitation_probability");
  const temps = readings.flatMap(reading => measures.map(field => reading[field])).filter(Number.isFinite);
  const min = precipitationOnly ? 0 : Math.min(...temps);
  const max = precipitationOnly ? 100 : Math.max(...temps);
  const span = max - min || 1;
  readings.forEach((reading, index) => {
    const row = element("div", null, hourly ? "day forecast-hourly-bar" : "day");
    const label = [hourly ? "time" : "date", "icon", "precipitation_probability"];
    for (const field of label) {
      if (field === "precipitation_probability") {
        const value = display(reading[field], "%");
        row.append(show(field) ? element("span", "💧" + value, null, "Precipitation probability") : element("span"));
      } else {
        row.append(show(field) ? forecastField(reading, field, interval, index) : element("span"));
      }
    }
    const values = measures.map(field => reading[field]);
    const range = element("span", null, "range", measures.map(field =>
      (field === "low" ? "Low" : field) + " " + display(reading[field], "°")).join(", "));
    const track = element("span", null, "range-track");
    range.append(
      element("span", show("low") ? display(reading.low, "°") : ""),
      track,
      element("span", show("high") ? display(reading.high, "°") : ""),
    );
    if (hourly && measures.length) range.lastChild.textContent = display(reading.temperature, "°");
    if (precipitationOnly || (values.length && values.every(Number.isFinite))) {
      const bar = element("span", null, "range-bar");
      const start = precipitationOnly || values.length === 1 ? min : values[0];
      const end = precipitationOnly ? reading.precipitation_probability : values.at(-1);
      if (Number.isFinite(end)) {
        bar.style.marginLeft = Math.max(0, ((start - min) / span) * 100) + "%";
        bar.style.width = Math.max(3, ((end - start) / span) * 100) + "%";
        track.append(bar);
      }
    }
    range.hidden = !measures.length && !precipitationOnly;
    row.append(range);
    target.append(row);
  });
}

const forecastRenderers = {
  cards: renderForecastCards,
  "horizontal-bars": renderForecastBars,
  chart(target, readings, interval, fields) {
    renderChart(readings, config.units, fields, { target, interval });
  },
};

function renderForecastViews(days) {
  const cutoff = Date.now() - 3600000;
  const forecasts = {
    daily: days,
    hourly: days.flatMap(day => day.hours).filter(hour => hour.epoch == null || hour.epoch * 1000 >= cutoff),
  };
  for (const { target, presentation, interval, count, fields } of window.dweatherLayouts.forecastViews()) {
    const cards = presentation === "cards";
    target.classList.toggle("hours", cards);
    target.classList.toggle("forecast-bars", presentation === "horizontal-bars");
    target.classList.toggle("chart", presentation === "chart");
    const legend = target.parentElement.querySelector(".chart-legend");
    if (legend) legend.hidden = presentation !== "chart";
    if (cards) {
      bindForecastStrip(target);
      target.tabIndex = 0;
      target.setAttribute("role", "region");
      target.setAttribute("aria-label", (interval === "hourly" ? "Hourly" : "Daily") +
        " forecast; drag or use left and right arrow keys to scroll");
    } else {
      for (const attribute of ["tabindex", "role", "aria-label"]) target.removeAttribute(attribute);
    }
    if (presentation !== "chart") target.replaceChildren();
    forecastRenderers[presentation](target, forecasts[interval].slice(0, count), interval, fields);
  }
}

function renderWeather(result) {
  lastWeatherResult = result;
  lastWeatherCity = selected;
  window.sunSky.render(result.weather, config.units, Boolean(result.stale), result.updated_at);
  const w = result.weather,
    c = w.current,
    days = w.days,
    unit = config.units === "imperial" ? "°F" : "°C",
    speed = config.units === "imperial" ? "mph" : "km/h";
  applyArtwork(w.artwork);
  const selectedCity = config.cities.find((city) => city.id === selected);
  $("city-name").textContent = selectedCity ? savedCityName(selectedCity) : cityDisplayName(w.city.name);
  $("temperature").textContent = display(c.temperature, unit);
  $("condition").textContent = c.conditions || "Conditions unavailable";
  $("hero-icon").replaceChildren(dweatherHero.weatherIcon(c.icon));
  $("hero-icon").setAttribute("aria-label", c.conditions || "Weather conditions");
  $("high-low").replaceChildren();
  if (days[0]) $("high-low").append(element("span", `↑ ${display(days[0].high, "°")}`, "hero-high"), element("span", `↓ ${display(days[0].low, "°")}`, "hero-low"));
  const summaryValue = (value, suffix) => value == null ? "unavailable" : display(value, suffix);
  const summary = `${c.conditions || "Conditions unavailable"} · ${summaryValue(c.temperature, unit)} · High ${summaryValue(days[0]?.high, "°")} · Low ${summaryValue(days[0]?.low, "°")}`;
  document.querySelector(".hero-summary").dataset.tooltip = summary;
  $("city-name").dataset.tooltip = summary;
  $("updated").dataset.epoch = String(result.updated_at);
  $("updated").dataset.stale = String(Boolean(result.stale));
  $("updated").title = `Updated ${new Date(result.updated_at * 1000).toLocaleString(undefined, { ...clockOptions() })}`;
  updateRelativeTime();
  const m = $("metrics");
  m.replaceChildren();
  const direction = windDirection(c.wind_direction);
  const metric = dweatherHero.metric;
  const wind = `${direction} ${display(c.wind_speed, ` ${speed}`)}`.trim();
  const sunrise = formatWallTime(days[0]?.sunrise);
  const sunset = formatWallTime(days[0]?.sunset);
  const humidity = display(c.humidity, "%");
  const uv = display(c.uv_index);
  const uvLevel = !Number.isFinite(c.uv_index) ? "Unavailable" : c.uv_index < 3 ? "Low" : c.uv_index < 6 ? "Moderate" : c.uv_index < 8 ? "High" : c.uv_index < 11 ? "Very high" : "Extreme";
  const feels = display(c.feels_like, unit);
  const visibility = display(c.visibility, config.units === "imperial" ? " mi" : " km");
  metric(m, "wind", wind, `Wind ${wind}`, c.wind_direction);
  metric(m, "sunrise", sunrise, `Sunrise ${sunrise}`);
  metric(m, "sunset", sunset, `Sunset ${sunset}`);
  metric(m, "humidity", humidity, `Relative humidity ${humidity}`);
  metric(m, "uv", uv, `UV Index: ${uv} (${uvLevel})`);
  metric(m, "feels", feels, `Feels like ${feels}`);
  metric(m, "visibility", visibility, `Visibility ${visibility}`);
  renderAlerts(w.alerts, selected);
  renderForecastViews(days);
  document.querySelector("footer").hidden = false;
}
function windDirection(degrees) {
  return Number.isFinite(degrees)
    ? [
        "N",
        "NNE",
        "NE",
        "ENE",
        "E",
        "ESE",
        "SE",
        "SSE",
        "S",
        "SSW",
        "SW",
        "WSW",
        "W",
        "WNW",
        "NW",
        "NNW",
      ][Math.round(degrees / 22.5) % 16]
    : "";
}
const systemTheme = window.matchMedia("(prefers-color-scheme: light)");
function applyWeatherTheme() {
  document.body.classList.toggle(
    "light",
    config.theme === "system" ? systemTheme.matches : config.theme === "light",
  );
  document.documentElement.removeAttribute("data-initial-theme");
  try {
    localStorage.setItem("dweather-theme", config.theme);
  } catch {
    /* System preference remains available without storage. */
  }
}
systemTheme.addEventListener("change", () => {
  if (config?.theme === "system") applyWeatherTheme();
});
const cityReadings = new Map();
let readingsGeneration = 0;
async function refreshCityReadings() {
  const generation = ++readingsGeneration;
  try {
    const result = await api("/api/readings");
    if (generation !== readingsGeneration || result.units !== config.units)
      return;
    for (const [id, reading] of Object.entries(result.readings)) {
      cityReadings.set(id, { ...reading, units: result.units });
    }
    renderCities();
  } catch {
    /* Missing cached readings remain blank until a city is selected. */
  }
}
async function removeSidebarCity(city) {
  if (
    !(await confirmDestructive(
      "Remove city?",
      `Remove ${savedCityName(city)} from dWeather?`,
      "Remove",
    ))
  )
    return;
  const response = await safeFetch(
    `/api/cities/${encodeURIComponent(city.id)}`,
    {
      method: "DELETE",
      headers: { "X-dWeather-Session": sessionToken },
    },
  );
  if (!response.ok) {
    const data = await response.json();
    throw Error(apiError(data));
  }
  cityReadings.delete(city.id);
  if (selected === city.id) {
    selected = null;
    applyArtwork(null);
  }
  await reloadConfig();
  if (!selected || !config.cities.some((c) => c.id === selected))
    selected = config.home_city || config.cities[0]?.id || null;
  renderCities();
  if (selected) await loadWeather();
  else { window.sunSky.render(null, config.units, false); notice(""); }
}
let cityMoveInProgress = false;
async function moveCity(id, target, after = false) {
  if (cityMoveInProgress) return;
  const ids = config.cities.map((c) => c.id),
    from = ids.indexOf(id),
    to = ids.indexOf(target);
  if (from < 0 || to < 0 || from === to) return;
  ids.splice(from, 1);
  const index = ids.indexOf(target) + (after ? 1 : 0);
  ids.splice(index, 0, id);
  cityMoveInProgress = true;
  try {
    await api("/api/cities/reorder", { ids });
    await reloadConfig();
    if (index === 0 && config.cities[0]?.id === id && config.home_city !== id) {
      const city = config.cities[0], previousHome = config.home_city;
      if (await confirmHomeCity(city)) {
        await reloadConfig();
        if (config.cities[0]?.id !== id || config.home_city !== previousHome) {
          notice("Cities changed. Please try again. (E_CONFLICT)");
        } else {
          await api("/api/settings", { home_city: id });
          await reloadConfig();
        }
      }
    }
    document.querySelectorAll(".city-row").forEach((row) => {
      if (row.dataset.cityId === id) row.querySelector(".city")?.focus();
    });
  } catch (error) {
    notice(error.message);
    await reloadConfig();
  } finally {
    cityMoveInProgress = false;
  }
}
function confirmHomeCity(city) {
  return new Promise((resolve) => {
    const dialog = element("dialog", null, "confirm-dialog");
    const heading = element("h2", `Set ${savedCityName(city)} as home?`);
    heading.id = "home-confirm-title";
    dialog.setAttribute("aria-labelledby", heading.id);
    const description = element("p", "You can keep the new order without changing your home city.");
    const actions = element("div", null, "dialog-actions");
    const keep = element("button", "Keep current home");
    const set = element("button", "Set as home");
    keep.type = set.type = "button";
    keep.onclick = () => dialog.close("keep");
    set.onclick = () => dialog.close("set");
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing && !event.repeat) {
        event.preventDefault();
        dialog.close("set");
      }
    });
    actions.append(keep, set);
    dialog.append(heading, description, actions);
    dialog.addEventListener("close", () => { const accepted = dialog.returnValue === "set"; dialog.remove(); resolve(accepted); }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
    set.focus();
  });
}
let cityDragActive = false, cityRenderPending = false;
const cityClockFormatters = new Map();
function updateCityClocks() {
  const now = new Date();
  for (const clock of $("cities").querySelectorAll(".city-local-time")) {
    const zone = clock.dataset.timezone;
    if (!cityClockFormatters.has(zone)) {
      try {
        cityClockFormatters.set(zone, new Intl.DateTimeFormat(undefined, {
          hour: "numeric", minute: "2-digit", timeZone: zone,
        }));
      } catch (error) {
        if (!(error instanceof RangeError)) throw error;
        cityClockFormatters.set(zone, null);
      }
    }
    const formatter = cityClockFormatters.get(zone);
    clock.hidden = !formatter;
    if (formatter) clock.textContent = formatter.format(now);
  }
}
function tickCityClocks() {
  updateCityClocks();
  setTimeout(tickCityClocks, 60000 - Date.now() % 60000);
}
tickCityClocks();

function renderCities() {
  if (cityDragActive) {
    cityRenderPending = true;
    return;
  }
  cityRenderPending = false;
  rebuildSavedCityLabels();
  const list = $("cities");
  list.replaceChildren();
  let draggedCity = null;
  const clearDropFeedback = () => list.querySelectorAll(".city-drop-before, .city-drop-after").forEach((row) => row.classList.remove("city-drop-before", "city-drop-after"));
  const dropPosition = (y) => {
    const rows = [...list.querySelectorAll(".city-row")];
    if (!rows.length) return null;
    for (const row of rows) {
      const rect = row.getBoundingClientRect();
      if (y < rect.top + rect.height / 2) return { row, after: false };
    }
    return { row: rows[rows.length - 1], after: true };
  };
  list.ondragover = (e) => {
    if (!draggedCity) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const position = dropPosition(e.clientY);
    clearDropFeedback();
    if (position) position.row.classList.add(position.after ? "city-drop-after" : "city-drop-before");
  };
  list.ondragleave = (e) => {
    if (!list.contains(e.relatedTarget)) clearDropFeedback();
  };
  list.ondrop = (e) => {
    if (!draggedCity) return;
    e.preventDefault();
    const position = dropPosition(e.clientY), id = draggedCity;
    clearDropFeedback();
    if (position) moveCity(id, position.row.dataset.cityId, position.after);
  };
  config.cities.forEach((city, index) => {
    const row = element(
      "div",
      null,
      `city-row ${city.id === selected ? "active" : ""}`,
    );
    row.dataset.cityId = city.id;
    row.draggable = true;
    row.addEventListener("dragstart", (e) => {
      cityDragActive = true;
      draggedCity = city.id;
      row.classList.add("city-dragging");
      e.dataTransfer.setData("text/plain", city.id);
      e.dataTransfer.effectAllowed = "move";
    });
    row.addEventListener("dragend", () => {
      cityDragActive = false;
      draggedCity = null;
      row.classList.remove("city-dragging");
      clearDropFeedback();
      if (cityRenderPending) renderCities();
    });
    const reading = cityReadings.get(city.id),
      current = reading?.units === config.units ? reading.current : null;
    const button = element("button", null, "city");
    button.type = "button";
    button.setAttribute(
      "aria-label",
      `Show weather for ${savedCityName(city)}; drag or use up and down arrows to reorder${reading?.stale ? ", cached data may be stale" : ""}`,
    );
    button.addEventListener("keydown", (e) => {
      if (!["ArrowUp", "ArrowDown"].includes(e.key)) return;
      e.preventDefault();
      const other = config.cities[index + (e.key === "ArrowUp" ? -1 : 1)];
      if (other) moveCity(city.id, other.id, e.key === "ArrowDown");
    });
    button.append(
      element("span", current ? icon(current.icon) : "☁", "city-icon"),
      element("span", savedCityName(city), "city-name"),
      element(
        "span",
        current ? display(current.temperature, "°") : "—",
        "city-temp",
      ),
    );
    if (reading?.timezone) {
      const clock = element("span", null, "city-local-time", "Local time");
      clock.dataset.timezone = reading.timezone;
      button.append(clock);
    }
    button.onclick = async () => {
      selected = city.id;
      applyArtwork(null);
      renderAlerts([], selected);
      renderCities();
      try {
        if (serverSupportsSession) {
          await api("/api/settings", { selected_city: city.id });
          config.selected_city = city.id;
        }
        await loadWeather();
      } catch (error) {
        notice(error.message);
      }
    };
    const remove = element("button", "✕", "city-remove", `Remove ${savedCityName(city)}`);
    remove.type = "button";
    remove.onclick = () =>
      removeSidebarCity(city).catch((e) => notice(e.message));
    row.append(button, remove);
    list.append(row);
  });
  updateCityClocks();
  $("empty").hidden = config.cities.length > 0;
  $("dashboard").hidden = config.cities.length === 0;
}
const DISMISSED_KEY = "dweather-dismissed-advisories";
let dismissedAlerts = new Map();
try {
  const saved = JSON.parse(localStorage.getItem(DISMISSED_KEY) || "{}");
  dismissedAlerts = new Map(
    Object.entries(saved)
      .filter(([, v]) => Array.isArray(v))
      .map(([k, v]) => [k, new Set(v.filter((x) => typeof x === "string"))]),
  );
} catch {
  /* Use session memory if storage is unavailable. */
}
function alertKey(a) {
  return JSON.stringify([a.event, null, a.onset || null, a.ends || null]);
}
for (const [city, keys] of dismissedAlerts) {
  dismissedAlerts.set(
    city,
    new Set(
      [...keys].map((key) => {
        try {
          const a = JSON.parse(key);
          return Array.isArray(a) && a.length === 4
            ? alertKey({ event: a[0], headline: a[1], onset: a[2], ends: a[3] })
            : key;
        } catch {
          return key;
        }
      }),
    ),
  );
}
const alertRestore = element(
  "button",
  "⚠ 0",
  "alert-restore",
  "Show weather warnings",
);
alertRestore.type = "button";
alertRestore.hidden = true;
alertRestore.setAttribute("aria-controls", "warning-tray");
alertRestore.setAttribute("aria-expanded", "false");
$("warning-controls").append(alertRestore);
const noticeRestore = element(
  "button",
  "↺",
  "notice-restore",
  "Show dismissed notices",
);
noticeRestore.type = "button";
noticeRestore.hidden = true;
noticeRestore.setAttribute("aria-controls", "warning-tray");
noticeRestore.setAttribute("aria-expanded", "false");
$("warning-controls").append(noticeRestore);
let warningOpen = false, warningAlertCount = 0, warningDismissedCount = 0;
const drawerPreferenceKey = "dweather-panel-resize:warning-open";
let drawerPreference = null, firstAlertRender = true, firstBackgroundCheck = true;
try {
  const saved = localStorage.getItem(drawerPreferenceKey);
  if (saved === "true" || saved === "false") drawerPreference = saved === "true";
} catch { /* Drawer remains usable without browser storage. */ }
let shownAlertKeys = new Set();
function setWarningOpen(open, userInitiated = false) {
  if (userInitiated) {
    drawerPreference = open;
    try {
      const before = localStorage.getItem(drawerPreferenceKey);
      localStorage.setItem(drawerPreferenceKey, String(open));
      if (before !== String(open)) {
        window.dweatherUsage.record("preference.changed", JSON.stringify({ preference: drawerPreferenceKey, before, after: open }));
      }
    } catch (error) {
      window.dweatherUsage.record("ui.error", error.stack || error);
    }
  }
  const tray = $("warning-tray");
  if (!open && tray.contains(document.activeElement)) {
    if (!alertRestore.hidden) alertRestore.focus();
    else if (!noticeRestore.hidden) noticeRestore.focus();
    else $("query").focus();
  }
  warningOpen = open;
  tray.classList.toggle("is-open", open);
  tray.inert = !open;
  tray.setAttribute("aria-hidden", String(!open));
  alertRestore.setAttribute("aria-expanded", String(open));
  noticeRestore.setAttribute("aria-expanded", String(open));
}
function updateWarningControls() {
  const notices = Number(Boolean($("notice").childElementCount)) +
    Number(!$("worker-warning").hidden) + Number(!$("config-warning").hidden);
  const total = warningAlertCount + warningDismissedCount;
  alertRestore.hidden = !total;
  alertRestore.textContent = `⚠ ${total} ${warningOpen ? '▾' : '▴'}`;
  const noticeTotal = notices + currentDismissedNoticeKeys().length;
  noticeRestore.hidden = !noticeTotal;
  noticeRestore.textContent = `↺ ${noticeTotal}`;
  if (!warningAlertCount && !notices && warningOpen) setWarningOpen(false);
}
function focusWarningControl() {
  if (!alertRestore.hidden) alertRestore.focus();
  else if (!noticeRestore.hidden) noticeRestore.focus();
  else $("query").focus();
}
$("warning-collapse").onclick = () => { setWarningOpen(false, true); updateWarningControls(); focusWarningControl(); };
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && warningOpen && !document.querySelector('dialog[open]')) {
    setWarningOpen(false, true); updateWarningControls(); focusWarningControl();
  }
});
function currentDismissedNoticeKeys() {
  const keys = [
    ...[...dismissedNotices].filter((key) => {
      try {
        const parts = JSON.parse(key);
        return (
          Array.isArray(parts) &&
          parts[0] === selected &&
          parts[1] === "cached-weather"
        );
      } catch {
        return false;
      }
    }),
    configNoticeKey,
    ...[...dismissedNotices].filter((key) => key.startsWith("background:")),
    ...[...dismissedNotices].filter(
      (key) =>
        key.startsWith("general:") &&
        (key.endsWith(`:${selected}`) || key.endsWith(":global")),
    ),
  ];
  return [...new Set(keys.filter((key) => key && dismissedNotices.has(key) &&
    (noticeExpiries[key] == null || noticeExpiries[key] > Date.now() / 1000)))];
}
let noticeRestoreTimer = null;
function updateNoticeRestore() {
  clearTimeout(noticeRestoreTimer);
  const keys = currentDismissedNoticeKeys();
  updateWarningControls();
  const deadlines = keys.map(key => noticeExpiries[key]).filter(Number.isFinite);
  if (deadlines.length) {
    const delay = Math.max(1, Math.min(2147483647, Math.ceil((Math.min(...deadlines) - Date.now() / 1000) * 1000)));
    noticeRestoreTimer = setTimeout(updateNoticeRestore, delay);
  }
}
noticeRestore.onclick = async () => {
  const keys = currentDismissedNoticeKeys();
  try {
    if (warningOpen) {
      setWarningOpen(false, true);
      updateWarningControls();
      return;
    }
    if (!keys.length) {
      setWarningOpen(true, true);
      updateWarningControls();
      return;
    }
    for (const key of keys)
      await persistDismissal("restore", "notice", "", key);
    setWarningOpen(true, true);
    configDismissed = false;
    updateNoticeRestore();
    if (lastDismissibleNotice && keys.includes(lastDismissibleNotice.key))
      notice(
        lastDismissibleNotice.message,
        true,
        lastDismissibleNotice.key,
        lastDismissibleNotice.autoAllowed,
      );
    if (configNoticeKey && keys.includes(configNoticeKey)) await reloadConfig();
    await checkBackground();
  } catch {
    notice(storageError("Could not restore notice"));
  }
};
let currentAlerts = [];
let alertTimers = [];
const endingAlerts = new Set();
function advisoryEnd(alert) {
  if (Number.isFinite(alert.ends_epoch) && alert.ends_epoch > 0) return alert.ends_epoch * 1000;
  if (typeof alert.ends !== "string" || !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(alert.ends)) return null;
  const end = Date.parse(alert.ends);
  return Number.isFinite(end) ? end : null;
}
function renderAlerts(alerts, cityId) {
  alertTimers.forEach(clearTimeout);
  alertTimers = [];
  currentAlerts = alerts;
  const box = $("alerts");
  box.replaceChildren();
  const dismissed = dismissedAlerts.get(cityId) || new Set();
  const activeAlerts = alerts.filter((a) => {
    const end = advisoryEnd(a);
    if (end === null) return true;
    if (end > Date.now()) {
      alertTimers.push(setTimeout(() => renderAlerts(currentAlerts, cityId), Math.min(2147483647, end - Date.now() + 1)));
      return true;
    }
    const key = alertKey(a);
    const identity = `${cityId}:${key}`;
    if (dismissed.has(key) && !endingAlerts.has(identity)) {
      endingAlerts.add(identity);
      persistDismissal("restore", "alert", cityId, key)
        .then(() => { if (cityId === selected) renderAlerts(currentAlerts, cityId); })
        .catch(() => notice(storageError("Could not remove ended advisory")))
        .finally(() => endingAlerts.delete(identity));
    }
    return false;
  });
  const displayedKeys = new Set();
  if (config.show_warnings)
    activeAlerts.forEach((a) => {
      const key = alertKey(a);
      if (dismissed.has(key)) return;
      displayedKeys.add(`${cityId}:${key}`);
      const row = element("div", null, "alert advisory");
      row.append(element("span", `⚠ ${a.headline || a.event}`));
      const close = element("button", "✕", null, "Dismiss advisory");
      close.type = "button";
      close.onclick = async () => {
        try {
          await persistDismissal("dismiss", "alert", cityId, key, advisoryEnd(a) === null ? null : advisoryEnd(a) / 1000);
          if (cityId === selected) renderAlerts(currentAlerts, cityId);
        } catch {
          notice(
            storageError("Could not save advisory dismissal"),
          );
        }
      };
      row.append(close);
      box.append(row);
      if (config.auto_dismiss_seconds > 0)
        alertTimers.push(
          setTimeout(() => close.click(), config.auto_dismiss_seconds * 1000),
        );
    });
  const count = config.show_warnings
    ? activeAlerts.filter((a) => dismissed.has(alertKey(a))).length
    : 0;
  warningAlertCount = displayedKeys.size;
  warningDismissedCount = count;
  if ([...displayedKeys].some(key => !shownAlertKeys.has(key)) && !(firstAlertRender && drawerPreference === false))
    setWarningOpen(true);
  firstAlertRender = false;
  for (const key of displayedKeys) shownAlertKeys.add(key);
  updateWarningControls();
}
alertRestore.onclick = async () => {
  try {
    if (warningOpen) setWarningOpen(false, true);
    else if (warningDismissedCount) {
      await persistDismissal("restore", "alert", selected, "");
      renderAlerts(currentAlerts, selected);
      setWarningOpen(true, true);
    } else setWarningOpen(!warningOpen, true);
    updateWarningControls();
  } catch {
    notice(
      storageError("Could not restore advisories"),
    );
  }
};
const tip = element("div", null, "instant-tip");
tip.setAttribute("role", "tooltip");
tip.hidden = true;
document.body.append(tip);
function convertTip(node) {
  node.dataset.tooltip = node.getAttribute("title");
  if (!node.hasAttribute("aria-label"))
    node.setAttribute("aria-label", node.dataset.tooltip);
  if (
    node.tagName === "SPAN" &&
    node.textContent.trim().length <= 4 &&
    !node.hasAttribute("role")
  )
    node.setAttribute("role", "img");
  node.removeAttribute("title");
}
function convertTips(root = document) {
  if (root.nodeType === 1 && root.hasAttribute("title")) convertTip(root);
  root.querySelectorAll?.("[title]").forEach(convertTip);
}
let tipTarget = null, tipSuppressed = null;
function showTip(target, pointer = null) {
  if (target === tipSuppressed) return;
  const text = target?.dataset.tooltip;
  if (!text) return;
  tipTarget = target;
  const layer = target.closest("dialog[open]") || document.body;
  if (tip.parentElement !== layer) layer.append(tip);
  tip.textContent = text;
  tip.hidden = false;
  const r = target.getBoundingClientRect(),
    t = tip.getBoundingClientRect();
  if (target.getAttribute("role") === "separator") {
    const x = pointer ? pointer.clientX : r.left + r.width / 2;
    const y = pointer ? pointer.clientY : r.top + r.height / 2;
    const left = x + 12 + t.width <= innerWidth - 4 ? x + 12 : x - t.width - 12;
    const top = y + 12 + t.height <= innerHeight - 4 ? y + 12 : y - t.height - 12;
    tip.style.left = `${Math.max(4, Math.min(innerWidth - t.width - 4, left))}px`;
    tip.style.top = `${Math.max(4, Math.min(innerHeight - t.height - 4, top))}px`;
    return;
  }
  if (target.classList.contains("metric")) {
    const x = pointer ? pointer.clientX : r.right;
    const y = pointer ? pointer.clientY : r.top + r.height / 2;
    const right = x + 10;
    const left = right + t.width <= innerWidth - 4 ? right : x - t.width - 10;
    tip.style.left = `${Math.max(4, Math.min(innerWidth - t.width - 4, left))}px`;
    tip.style.top = `${Math.max(4, Math.min(innerHeight - t.height - 4, y - t.height / 2))}px`;
    return;
  }
  tip.style.left = `${Math.max(4, Math.min(innerWidth - t.width - 4, r.left + r.width / 2 - t.width / 2))}px`;
  const chart = target.classList.contains("chart-hit") ? target.ownerSVGElement : null;
  const chartRect = chart?.getBoundingClientRect();
  const fitted = chart?.closest(".window-fit");
  const chartCenter = fitted ? 0.5 : 152.5 / 230;
  const top = chartRect ? chartRect.top + chartRect.height * chartCenter - t.height / 2 : r.top - t.height - 8;
  tip.style.top = `${Math.max(4, Math.min(innerHeight - t.height - 4, top))}px`;
}
convertTips();
new MutationObserver((records) =>
  records.forEach((r) => {
    if (r.type === "attributes") convertTips(r.target);
    else r.addedNodes.forEach(convertTips);
  }),
).observe(document.body, {
  subtree: true,
  childList: true,
  attributes: true,
  attributeFilter: ["title"],
});
document.addEventListener("click", (e) => {
  const button = e.target.closest?.(".sidebar-warnings button");
  if (button) {
    tip.hidden = true;
    tipTarget = null;
    tipSuppressed = button;
  }
});
document.addEventListener("pointerdown", (e) => {
  const target = e.target.closest?.('[role="separator"][data-tooltip]');
  if (target && e.button === 0) {
    tip.hidden = true;
    tipTarget = null;
    tipSuppressed = target;
  }
});
document.addEventListener("pointerover", (e) => {
  const target = e.target.closest?.("[data-tooltip]");
  if (target && (e.pointerType === "mouse" || !target.hasAttribute("data-tooltip-hover-only"))) showTip(target, e);
});
document.addEventListener("pointermove", (e) => {
  const target = e.target.closest?.('.metric[data-tooltip], [role="separator"][data-tooltip]');
  if (target && target === tipTarget && !tip.hidden) showTip(target, e);
});
document.addEventListener("pointerout", (e) => {
  const target = e.target.closest?.("[data-tooltip]");
  if (target && target === tipSuppressed && !target.contains(e.relatedTarget)) tipSuppressed = null;
  if (
    target &&
    target === tipTarget &&
    !target.contains(e.relatedTarget) &&
    (target.hasAttribute("data-tooltip-hover-only") || !target.contains(document.activeElement))
  )
    tip.hidden = true;
});
document.addEventListener("focusin", (e) => {
  const target = e.target.closest?.("[data-tooltip]:not([data-tooltip-hover-only])");
  if (target) {
    showTip(target);
    // Focus can scroll the chart after focusin; remeasure once the browser lays it out.
    if (target.classList.contains("chart-hit")) requestAnimationFrame(() => {
      if (tipTarget === target && !tip.hidden) showTip(target);
    });
  }
});
document.addEventListener("focusout", (e) => {
  const target = e.target.closest?.("[data-tooltip]");
  if (target && target === tipSuppressed) tipSuppressed = null;
  if (target && target === tipTarget) tip.hidden = true;
});
function repositionTip() {
  if (tip.hidden) return;
  if (tipTarget?.classList.contains("chart-hit")) showTip(tipTarget);
  else if (tipTarget?.getAttribute("role") === "separator") {
    if (tipTarget.contains(document.activeElement)) showTip(tipTarget);
    else tip.hidden = true;
  }
  else if (tipTarget?.classList.contains("metric")) {
    if (tipTarget.contains(document.activeElement)) showTip(tipTarget);
    else tip.hidden = true;
  }
}
window.addEventListener("scroll", repositionTip, true);
window.addEventListener("resize", repositionTip);

async function initialize() {
  try {
    const initial = await api("/api/bootstrap");
    window.dweatherLayouts.init(initial.layout_profiles, () => {
      if (lastWeatherResult && lastWeatherCity === selected) renderWeather(lastWeatherResult);
    });
    sessionToken = initial.token || "";
    window.dweatherUsage.connect(sessionToken);
    serverSupportsSession = !!initial.token;
    dismissalPath = initial.paths?.dismissals || null;
    const legacyAlerts = [...dismissedAlerts].flatMap(([city, keys]) =>
      [...keys].map((key) => ({ city, key })),
    );
    const legacyNotices = [...dismissedNotices]
      .map((key) => {
        if (key === "background-status") return "background:E_BACKGROUND";
        if (
          ["background:", "general:", "config:"].some((prefix) =>
            key.startsWith(prefix),
          )
        )
          return key;
        try {
          const data = JSON.parse(key);
          if (!Array.isArray(data) || !data[0]) return null;
          if (data[1] === "cached-weather" && data[2]) return key;
          const oldWarning =
            data[1] === "cached-weather"
              ? "unavailable"
              : String(data[1] || "");
          const code = /HTTP 40[13]/.test(oldWarning)
            ? "E_AUTH"
            : oldWarning.includes("may be out of date")
              ? "STALE"
              : "E_PROVIDER";
          return JSON.stringify([data[0], "cached-weather", code]);
        } catch {
          return null;
        }
      })
      .filter(Boolean);
    if (initial.dismissals) {
      dismissedNotices = new Set(initial.dismissals.notices);
      noticeExpiries = initial.dismissals.notice_expiries || {};
      dismissedAlerts = new Map(
        Object.entries(initial.dismissals.alerts).map(([city, keys]) => [
          city,
          new Set(keys),
        ]),
      );
      try {
        for (const item of legacyAlerts)
          if (!dismissedAlerts.get(item.city)?.has(item.key))
            await persistDismissal("dismiss", "alert", item.city, item.key);
        for (const key of legacyNotices)
          if (!dismissedNotices.has(key))
            await persistDismissal("dismiss", "notice", "", key);
        localStorage.removeItem(DISMISSED_KEY);
        localStorage.removeItem(dismissedNoticesKey);
      } catch {
        notice(
          storageError("Could not migrate saved dismissals"),
        );
      }
    } else if (serverSupportsSession)
      notice(
        storageError("Could not read saved dismissals"),
      );
    if (!serverSupportsSession) {
      dismissedNotices = new Set(legacyNotices);
      try {
        localStorage.setItem(
          dismissedNoticesKey,
          JSON.stringify(legacyNotices),
        );
      } catch {
        /* Keep session state. */
      }
      $("idle-minutes").closest("label").hidden = true;
      $("auto-dismiss-seconds").closest("label").hidden = true;
      $("hidden-notice-seconds").closest("label").hidden = true;
    }
    await reloadConfig(initial.config);
    for (const [id, reading] of Object.entries(initial.readings || {}))
      cityReadings.set(id, { ...reading, units: config.units });
    if (config.cities.length) {
      selected =
        config.home_city || config.selected_city || config.cities[0].id;
      renderCities();
      if (initial.weather) {
        renderWeather(initial.weather);
        if (initial.weather.stale) loadWeather();
      } else {
        $("city-name").textContent =
          savedCityName(config.cities.find((c) => c.id === selected));
        $("temperature").textContent = "—";
        loadWeather(false, true);
      }
    } else if (config.api_key_set) {
      try {
        await locate();
      } catch {
        notice("Could not guess your city. Search for it above. (E_LOCATION)");
      }
    }
  } catch (e) {
    notice(e.message);
  }
}
initialize();
let workerWarningText = "",
  workerTimer = null;
async function checkBackground() {
  try {
    const status = await api("/api/background-status"),
      box = $("worker-warning");
    const warningKey = `background:${status.code || "E_BACKGROUND"}`;
    if (!status.error || dismissedNotices.has(warningKey)) {
      clearTimeout(workerTimer);
      workerWarningText = "";
      box.replaceChildren();
      box.hidden = true;
      updateNoticeRestore();
      return;
    }
    if (workerWarningText === status.error && !box.hidden) return;
    workerWarningText = status.error;
    box.replaceChildren(element("span", status.error));
    const close = element(
      "button",
      "✕",
      "notice-dismiss",
      "Dismiss background warning",
    );
    close.type = "button";
    close.onclick = async () => {
      try {
        await persistDismissal("dismiss", "notice", "", warningKey);
        box.hidden = true;
        updateNoticeRestore();
      } catch {
        notice(
          storageError("Could not save warning dismissal"),
        );
      }
    };
    box.append(close);
    box.hidden = false;
    if (!(firstBackgroundCheck && drawerPreference === false)) setWarningOpen(true);
    updateWarningControls();
  } catch {
    /* The ordinary request path reports service errors. */
  } finally {
    firstBackgroundCheck = false;
  }
}
checkBackground();
setInterval(() => {
  checkBackground();
  if (serverSupportsSession) api("/api/activity").catch(() => {});
}, 30000);

