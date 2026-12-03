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
  const footer = shell.querySelector("footer");
  const empty = document.querySelector("#empty");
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
  let profiles = [], active = null, forecastViews = defaults, columnGroups = [], fitRoots = [], redraw;

  function createForecastPanel({ id, presentation }) {
    const node = document.createElement("section");
    node.className = "panel";
    node.dataset.layoutPanel = id;
    const title = document.createElement("h3");
    title.textContent = id;
    const content = document.createElement("div");
    if (presentation === "chart") {
      const heading = panels.get("temperature-precipitation").node.querySelector(".chart-heading").cloneNode(true);
      const text = heading.querySelector("[data-layout-title]");
      text.textContent = id;
      node.append(heading, content);
      return { node, title: text, content };
    }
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
    const [city, content, ...extra] = profile.display.columns;
    if (extra.length || city.id !== "city-selector" || content.title || size(content) !== "1fr") return false;
    const rows = content.rows;
    if (rows?.length !== 3) return false;
    const [current, hourly, outlook] = rows;
    if (current.id !== builtInGroups[0][0] || hourly.id !== builtInGroups[1][0] ||
        rows.some(row => size(row, "auto") !== "auto") || outlook.title ||
        outlook.columns?.length !== builtInGroups[2].length) return false;
    const tracks = ["1fr", "1.35fr", "0.85fr"];
    if (!outlook.columns.every((column, index) =>
      column.id === builtInGroups[2][index] && size(column) === tracks[index])) return false;
    const rules = outlook.breakpoints || [];
    const medium = rules.find(rule => rule.max_width_px === 900);
    const narrow = rules.find(rule => rule.max_width_px === 650);
    return rules.length === 2 &&
      medium?.columns.length === 2 && medium.columns.every(track => size(track) === "1fr") &&
      medium.panel_spans?.["sun-sky"] === 2 && !Object.entries(medium.panel_spans)
        .some(([id, span]) => id !== "sun-sky" && span !== 1) &&
      narrow?.columns.length === 1 && size(narrow.columns[0]) === "1fr";
  }

  function gridTrack(track) {
    return track.endsWith("fr") ? "minmax(0, " + track + ")" : track;
  }

  function reflow() {
    const columns = active?.display.columns ?? [];
    const cityIndex = columns.findIndex(node => node.id === "city-selector");
    const city = columns[cityIndex];
    const stacked = city && window.innerWidth <= (city.stack_above_main_at_or_below_px ?? 650);
    shell.classList.toggle("profile-sidebar", Boolean(city));
    shell.classList.toggle("profile-sidebar-stacked", Boolean(stacked));
    const sidebarSize = city ? size(city, "340px") : "340px";
    const useSavedSidebar = !city || (sidebarSize === "340px" && cityIndex === 0);
    const sidebarTrack = useSavedSidebar ? "var(--sidebar-width, 340px)" : gridTrack(sidebarSize);
    shell.classList.toggle("profile-fixed-sidebar", !useSavedSidebar);
    shell.style.setProperty("--profile-sidebar-width", sidebarTrack);
    if (!shell.classList.contains("profile-root-grid")) return;

    const tracks = columns.map((node, index) => index === cityIndex ? sidebarTrack : gridTrack(size(node)));
    shell.style.setProperty("--profile-root-tracks", stacked ? "minmax(0, 1fr)" : tracks.join(" "));
    sidebar.style.gridColumn = stacked ? "1" : String(cityIndex + 1);
    empty.style.gridColumn = stacked || cityIndex !== 0 ? "1" : "2";
    let dashboardIndex = 0;
    columns.forEach((node, index) => {
      if (index !== cityIndex) rowsHost.children[dashboardIndex++].style.gridColumn = stacked ? "1" : String(index + 1);
    });

    if (active?.display.fit_window) footer.style.gridColumn = rowsHost.lastElementChild.style.gridColumn;

    for (const { node, grid } of columnGroups) {
      const tracks = columnPlan(node);
      const breakpoint = breakpointFor(node);
      grid.style.gridTemplateColumns = tracks.map(gridTrack).join(" ");
      node.columns.forEach((column, index) => {
        const wrap = !node.breakpoints?.length && tracks.length === 2 &&
          node.columns.length % 2 && index === node.columns.length - 1;
        const span = breakpoint?.panel_spans?.[column.id] ?? (wrap ? 2 : 1);
        grid.children[index].style.gridColumn = span > 1 ? "span " + span : "";
      });
    }
    window.dweatherFit.schedule();
  }

  function forecastView(node) {
    const known = panels.get(node.id);
    const view = known ?? createForecastPanel(node);
    if (node.title) view.title.textContent = node.title;
    if (!view.content) return view.node;
    const { interval, count } = active.datasets[node.dataset];
    forecastViews.push({ interval, count, presentation: node.presentation, fields: node.fields, target: view.content });
    return view.node;
  }

  function renderNode(node) {
    const children = node.columns ?? node.rows;
    if (!children) return { node, element: forecastView(node) };

    const group = document.createElement(node.title ? "section" : "div");
    group.className = node.title ? "panel layout-profile-group" : "layout-profile-group";
    if (node.id) group.dataset.layoutGroup = node.id;
    if (node.title) {
      group.setAttribute("aria-label", node.title);
      const title = document.createElement("h3");
      title.textContent = node.title;
      group.append(title);
    }
    const grid = document.createElement("div");
    grid.className = node.columns ? "layout-profile-row" : "layout-profile-stack";
    const branches = children.map(renderNode);
    grid.append(...branches.map(branch => branch.element));
    if (node.columns) columnGroups.push({ node, grid });
    else if (!active.display.fit_window) grid.style.gridTemplateRows = children.map(child => gridTrack(size(child, "auto"))).join(" ");
    group.append(grid);
    return { node, element: group, grid, branches };
  }

  function arrange(profile) {
    active = profile;
    const fit = profile?.display.fit_window === true;
    const legacy = !fit && matchesBuiltIn(profile);
    dashboard.classList.toggle("profile-layout", !legacy);
    shell.classList.toggle("profile-root-grid", !legacy);
    sidebar.style.gridColumn = "";
    empty.style.gridColumn = "";
    footer.style.gridColumn = "";
    for (const panel of panels.values()) {
      panel.title.textContent = panel.text;
      panel.node.style.gridColumn = "";
      unused.append(panel.node);
    }
    rowsHost.replaceChildren();
    columnGroups = [];
    fitRoots = [];
    bottom.hidden = !legacy;
    forecastViews = profile ? [] : defaults;

    const columns = profile?.display.columns ?? [];
    const city = columns.find(node => node.id === "city-selector");
    if (city?.title) sidebar.setAttribute("aria-label", city.title);
    else sidebar.removeAttribute("aria-label");
    if (legacy) {
      if (profile) {
        const [current, hourly, outlook] = columns[1].rows;
        for (const node of [current, hourly, ...outlook.columns]) forecastView(node);
      }
      for (const [id] of builtInGroups.slice(0, 2)) dashboard.insertBefore(panels.get(id).node, bottom);
      for (const id of builtInGroups[2]) {
        bottom.insertBefore(panels.get(id).node, bottom.querySelector(".panel-resize-handle"));
      }
    } else {
      for (const node of columns) {
        if (node === city) continue;
        const cell = document.createElement("div");
        cell.className = "layout-profile-root-item";
        const branch = renderNode(node);
        cell.append(branch.element);
        fitRoots.push(branch);
        rowsHost.append(cell);
      }
    }
    window.dweatherFit.configure(fit ? fitRoots : []);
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
