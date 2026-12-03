/* Keep the existing weather views mounted as profiles arrange them into rows. */
window.dweatherLayouts = (() => {
  const key = "dweather-layout-profile";
  const picker = document.querySelector("#layout-profile");
  const status = document.querySelector("#layout-profile-status");
  const announcer = document.querySelector("#layout-profile-announcement");
  const info = document.querySelector("#layout-profile-info");
  const dashboard = document.querySelector("#dashboard");
  const shell = document.querySelector(".layout");
  const sidebar = document.querySelector("#city-sidebar");
  const bottom = dashboard.querySelector(".bottom");
  const panels = new Map([...dashboard.querySelectorAll("[data-layout-panel]")].map(marker => {
    const node = marker.closest(".panel");
    return [marker.dataset.layoutPanel, {
      node, title: node.querySelector("[data-layout-title]"), content: node.querySelector("[data-forecast-content]"),
    }];
  }));
  for (const panel of panels.values()) panel.text = panel.title.textContent;
  const rowsHost = document.createElement("div");
  rowsHost.className = "layout-profile-rows";
  const unused = document.createElement("div");
  unused.hidden = true;
  dashboard.prepend(rowsHost, unused);

  const builtInGroups = [
    ["current-conditions"],
    ["hourly-forecast"],
    ["daily-forecast", "temperature-precipitation", "sun-sky"],
  ];
  const defaults = [
    ["hourly-forecast", { interval: "hourly", count: 24, presentation: "cards",
      fields: ["time", "icon", "temperature", "precipitation_probability"] }],
    ["daily-forecast", { interval: "daily", count: 10, presentation: "horizontal-bars",
      fields: ["date", "icon", "low", "high", "precipitation_probability"] }],
    ["temperature-precipitation", { interval: "daily", count: 10, presentation: "chart",
      fields: ["date", "high", "low", "precipitation_probability"] }],
  ].map(([id, settings]) => ({ ...settings, target: panels.get(id).content }));
  let profiles = [], active = null, forecastViews = defaults, redraw;

  function createForecastPanel(id) {
    const node = document.createElement("section");
    node.className = "panel";
    node.dataset.layoutPanel = id;
    const title = document.createElement("h3");
    const content = document.createElement("div");
    node.append(title, content);
    return { node, title, content };
  }

  function size(track, fallback = "1fr") {
    if (track.default_size_px != null) return track.default_size_px + "px";
    if (track.default_size_percent != null) return track.default_size_percent + "%";
    if (track.default_size_weight != null) return track.default_size_weight + "fr";
    return fallback;
  }

  function breakpointFor(row) {
    return row.breakpoints?.filter(rule => window.innerWidth <= rule.max_width_px)
      .reduce((best, rule) => !best || rule.max_width_px < best.max_width_px ? rule : best, null);
  }

  function columnPlan(row) {
    const breakpoint = breakpointFor(row);
    if (breakpoint) return breakpoint.columns.map(track => size(track));
    if (row.breakpoints?.length || window.innerWidth > 900) return row.columns.map(track => size(track));
    return Array.from({ length: Math.min(row.columns.length, window.innerWidth <= 650 ? 1 : 2) }, () => "1fr");
  }

  function matchesBuiltIn(profile) {
    if (!profile) return true;
    const rows = profile.right.rows;
    if (rows.length !== 3) return false;
    const standardTracks = [["1fr"], ["1fr"], ["1fr", "1.35fr", "0.85fr"]];
    if (!rows.every((row, index) => row.columns.length === builtInGroups[index].length &&
        row.columns.every((column, slot) => column.panel.id === builtInGroups[index][slot] &&
          size(column) === standardTracks[index][slot]) && size(row, "auto") === "auto")) return false;
    const rules = rows[2].breakpoints || [];
    const medium = rules.find(rule => rule.max_width_px === 900);
    const narrow = rules.find(rule => rule.max_width_px === 650);
    return !rows[0].breakpoints?.length && !rows[1].breakpoints?.length && rules.length === 2 &&
      medium?.columns.length === 2 && medium.columns.every(track => size(track) === "1fr") &&
      medium.panel_spans?.["sun-sky"] === 2 && !Object.entries(medium.panel_spans)
        .some(([id, span]) => id !== "sun-sky" && span !== 1) &&
      narrow?.columns.length === 1 && size(narrow.columns[0]) === "1fr";
  }

  function reflow() {
    const left = active?.left;
    const stacked = left && window.innerWidth <= (left.stack_above_main_at_or_below_px || 650);
    shell.classList.toggle("profile-sidebar", Boolean(left));
    shell.classList.toggle("profile-sidebar-stacked", Boolean(stacked));
    const sidebarSize = left ? size(left, "340px") : "340px";
    const useSavedSidebar = sidebarSize === "340px";
    const simpleGridWidth = sidebarSize.endsWith("fr") ? "minmax(0, " + sidebarSize + ")" : sidebarSize;
    shell.classList.toggle("profile-fixed-sidebar", !useSavedSidebar);
    shell.style.setProperty("--profile-sidebar-width", useSavedSidebar ? "var(--sidebar-width, 340px)" : simpleGridWidth);
    if (!dashboard.classList.contains("profile-layout")) return;
    active.right.rows.forEach((row, index) => {
      const node = rowsHost.children[index];
      const tracks = columnPlan(row);
      const breakpoint = breakpointFor(row);
      node.style.gridTemplateColumns = tracks.map(track => track.endsWith("fr") ? "minmax(0, " + track + ")" : track).join(" ");
      row.columns.forEach(({ panel }, column) => {
        const responsiveSpan = !row.breakpoints?.length && tracks.length === 2 &&
          row.columns.length % 2 && column === row.columns.length - 1 ? 2 : 1;
        const span = breakpoint?.panel_spans?.[panel.id] || responsiveSpan;
        node.children[column].style.gridColumn = span > 1 ? "span " + span : "";
      });
    });
  }

  function arrange(profile) {
    active = profile;
    const legacy = matchesBuiltIn(profile);
    dashboard.classList.toggle("profile-layout", !legacy);
    for (const panel of panels.values()) {
      panel.title.textContent = panel.text;
      panel.node.style.gridColumn = "";
      unused.append(panel.node);
    }
    rowsHost.replaceChildren();
    bottom.hidden = !legacy;
    const views = new Map(panels);
    forecastViews = profile ? [] : defaults;
    for (const row of profile?.right.rows || []) {
      for (const { panel } of row.columns) {
        const view = views.get(panel.id) || createForecastPanel(panel.id);
        views.set(panel.id, view);
        view.title.textContent = panel.title;
        if (!view.content) continue;
        const { interval, count } = profile.datasets[panel.dataset];
        forecastViews.push({ interval, count, presentation: panel.presentation,
          fields: panel.fields, target: view.content });
      }
    }
    if (legacy) {
      for (const [id] of builtInGroups.slice(0, 2)) dashboard.insertBefore(panels.get(id).node, bottom);
      for (const id of builtInGroups[2]) {
        bottom.insertBefore(panels.get(id).node, bottom.querySelector(".panel-resize-handle"));
      }
    } else {
      rowsHost.style.gridTemplateRows = profile.right.rows.map(row => size(row, "auto")).join(" ");
      for (const row of profile.right.rows) {
        const node = document.createElement("div");
        node.className = "layout-profile-row";
        for (const { panel } of row.columns) node.append(views.get(panel.id).node);
        rowsHost.append(node);
      }
    }
    const sidebarName = profile?.left.title;
    if (sidebarName) sidebar.setAttribute("aria-label", sidebarName);
    else sidebar.removeAttribute("aria-label");
    reflow();
  }

  function apply(chosen, announced = false) {
    const explicit = profiles.find(profile => profile.profile === chosen);
    const resolved = explicit || profiles.find(profile => profile.profile === "default") || profiles[0];
    picker.value = explicit?.profile || "";
    picker.disabled = !resolved;
    info.hidden = Boolean(resolved);
    status.hidden = Boolean(explicit);
    status.textContent = resolved ? "Using: " + resolved.profile : "No usable profiles · using built-in";
    if (announced) announcer.textContent = explicit ? "Using: " + explicit.profile : "";
    if ((resolved || null) !== active) {
      arrange(resolved || null);
      redraw?.();
    }
  }

  picker.addEventListener("change", () => {
    const choice = picker.value;
    try {
      if (choice) localStorage.setItem(key, choice);
      else localStorage.removeItem(key);
    } catch { /* Dashboard switching still works for this page. */ }
    apply(choice, true);
  });
  window.addEventListener("resize", reflow);

  return {
    init(available, render) {
      profiles = Array.isArray(available) ? available : [];
      redraw = render;
      picker.replaceChildren(new Option(profiles.length ? "Automatic" : "Automatic (built-in)", ""));
      for (const profile of profiles) picker.add(new Option(profile.profile, profile.profile));
      let saved;
      try { saved = localStorage.getItem(key); } catch { /* Resolve Automatic. */ }
      apply(saved);
    },
    forecastViews() { return forecastViews; },
  };
})();
