/* Render the weather chart and its accessible readouts. */
const weatherCharts = new WeakMap();

function resizeWeatherChart(target, fitted) {
  const chart = weatherCharts.get(target);
  // Skip panels whose chart has since been replaced by other content (e.g. a layout switch to cards).
  if (!chart || !(target.firstElementChild instanceof SVGSVGElement)) return;
  // The SVG is absolutely positioned, so the container's size comes only from layout.
  const { width, height } = chartSize(target);
  if (!width || !height || (chart.width === width && chart.height === height && chart.fitted === fitted)) return;
  Object.assign(chart, { width, height, fitted });
  drawWeatherChart(target, chart);
}

// Draw at the box's real pixel size (never narrower than --chart-min-width) so labels keep their size.
function chartSize(target) {
  const floor = parseFloat(getComputedStyle(target).getPropertyValue("--chart-min-width")) || 0;
  return { width: Math.max(target.clientWidth, floor) || 400, height: target.clientHeight || 230 };
}

const chartObserver = new ResizeObserver(entries => {
  for (const { target } of entries) resizeWeatherChart(target, target.closest(".window-fit") !== null);
});
const observedCharts = new WeakSet();
function observeWeatherChart(target) {
  if (observedCharts.has(target)) return;
  observedCharts.add(target);
  chartObserver.observe(target);
}

function renderChart(readings, units, fields = ["date", "high", "low", "precipitation_probability"],
    { target = $("chart"), interval = "daily" } = {}) {
  const has = field => fields.includes(field);
  const hourly = interval === "hourly";
  const series = [["high", "var(--chart-high)"], ["low", "var(--chart-low)"], ["temperature", "var(--chart-high)"]]
    .filter(([key]) => has(key));
  const legend = target.parentElement.querySelector(".chart-legend");
  if (legend) {
    legend.hidden = hourly || !series.length;
    for (const item of legend.querySelectorAll("[data-chart-series]")) item.hidden = !has(item.dataset.chartSeries);
  }
  if (!readings.length) {
    weatherCharts.delete(target);
    target.replaceChildren();
    return;
  }
  const fitted = target.closest(".window-fit") !== null && target.firstElementChild !== null;
  const chart = { readings, units, fields, hourly, series, fitted,
    ...chartSize(target) };
  weatherCharts.set(target, chart);
  observeWeatherChart(target);
  drawWeatherChart(target, chart);
}

function drawWeatherChart(target, { readings, units, fields, hourly, series, width, height, fitted }) {
  const has = field => fields.includes(field);
  const previousHit = document.activeElement?.closest(".chart-hit");
  const focused = previousHit && target.contains(previousHit) ? Number(previousHit.dataset.point) : null;
  const remembered = Number(target.querySelector('.chart-hit[tabindex="0"]')?.dataset.point ?? 0);
  const current = Math.min(focused ?? remembered, readings.length - 1);
  const ns = "http://www.w3.org/2000/svg",
    svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("role", "group");
  svg.setAttribute(
    "aria-label",
    `${readings.length}-${hourly ? "hour" : "day"} forecast chart`,
  );
  if (fitted) svg.setAttribute("aria-description", "Use the left and right arrow keys, Home, and End to explore forecasts.");
  const vals = readings.flatMap(d => series.map(([key]) => d[key])).filter(Number.isFinite),
    low = vals.length ? Math.min(...vals) : 0,
    high = vals.length ? Math.max(...vals) : 1;
  // Four evenly spaced, rounded ticks must cover all temperatures, including negatives.
  const roughStep = Math.max((high - low) / 3, 1);
  let magnitude = 10 ** Math.floor(Math.log10(roughStep));
  let step = [1, 2, 5, 10].map((n) => n * magnitude).find((n) => n >= roughStep);
  let min = Math.floor(low / step) * step;
  while (min + 3 * step < high) {
    magnitude = 10 ** Math.floor(Math.log10(step));
    step = [2, 5, 10, 20].map((n) => n * magnitude).find((n) => n > step);
    min = Math.floor(low / step) * step;
  }
  const span = 3 * step;
  const left = 56;
  const tickX = 42;
  const axisLeft = 48;
  const right = width - 36;
  const axisRight = right + 8;
  const baselineY = height - 30;
  const rainHeight = Math.min(30, height * 0.16);
  const plotTop = 27;
  const plotBottom = baselineY - rainHeight - 10;
  const spacing = (right - left) / Math.max(1, readings.length - 1);
  const x = i => left + i * spacing;
  const y = value => plotBottom - ((value - min) * (plotBottom - plotTop)) / span;
  const hitRadius = Math.min(18, spacing / 2);
  const rainWidth = Math.min(10, spacing * 0.8);
  const timeLabels = [];
  const axisFontSize = "14";
  const unit = document.createElementNS(ns, "text");
  unit.setAttribute("x", tickX);
  unit.setAttribute("y", "13");
  unit.setAttribute("text-anchor", "end");
  unit.setAttribute("fill", "currentColor");
  unit.setAttribute("font-size", axisFontSize);
  unit.setAttribute("class", "chart-temperature-unit");
  unit.textContent = units === "metric" ? "°C" : "°F";
  if (series.length) svg.append(unit);
  for (let i = 3; series.length && i >= 0; i--) {
    const value = min + i * step,
      grid = document.createElementNS(ns, "line"),
      label = document.createElementNS(ns, "text");
    grid.setAttribute("x1", axisLeft);
    grid.setAttribute("x2", axisRight);
    grid.setAttribute("y1", String(y(value)));
    grid.setAttribute("y2", String(y(value)));
    grid.setAttribute("stroke", "currentColor");
    grid.setAttribute("stroke-opacity", "0.18");
    grid.setAttribute("stroke-dasharray", "3 3");
    svg.append(grid);
    label.setAttribute("x", tickX);
    label.setAttribute("y", String(y(value) + (i === 3 ? 6 : 4)));
    label.setAttribute("text-anchor", "end");
    label.setAttribute("fill", "currentColor");
    label.setAttribute("font-size", axisFontSize);
    label.setAttribute("class", "chart-temperature-tick");
    label.textContent = `${Number(value.toFixed(2))}°`;
    svg.append(label);
  }
  const baseline = document.createElementNS(ns, "line");
  baseline.setAttribute("x1", axisLeft);
  baseline.setAttribute("x2", axisRight);
  baseline.setAttribute("y1", baselineY);
  baseline.setAttribute("y2", baselineY);
  baseline.setAttribute("stroke", "currentColor");
  baseline.setAttribute("stroke-opacity", "0.25");
  if (has("precipitation_probability")) svg.append(baseline);
  const rain = document.createElementNS(ns, "g"),
    drop = document.createElementNS(ns, "path");
  rain.setAttribute("role", "img");
  rain.setAttribute("transform", `translate(0 ${baselineY - 194.5})`);
  if (!fitted) rain.setAttribute("tabindex", "0");
  rain.setAttribute("aria-label", "Precipitation probability (%)");
  rain.dataset.tooltip = "Precipitation probability (%)";
  drop.setAttribute("d", "M 18 171 C 16 175 12 179 12 182 A 6 6 0 0 0 24 182 C 24 179 20 175 18 171 Z");
  drop.setAttribute("fill", "#3b82f6");
  rain.append(drop);
  if (has("precipitation_probability")) svg.append(rain);
  for (const [key, color] of series) {
    const line = document.createElementNS(ns, "polyline");
    line.setAttribute(
      "points",
      readings
        .map((d, i) =>
          Number.isFinite(d[key])
            ? `${x(i)},${y(d[key])}`
            : null,
        )
        .filter(Boolean)
        .join(" "),
    );
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", color);
    line.setAttribute("stroke-width", "3");
    line.setAttribute("stroke-linejoin", "round");
    line.setAttribute("stroke-linecap", "round");
    svg.append(line);
    readings.forEach((reading, i) => {
      if (!Number.isFinite(reading[key])) return;
      const point = document.createElementNS(ns, "circle");
      point.setAttribute("cx", x(i));
      point.setAttribute("cy", y(reading[key]));
      point.setAttribute("r", fitted ? Math.min(3, spacing / 3) : 3);
      point.setAttribute("fill", color);
      svg.append(point);
    });
  }
  readings.forEach((d, i) => {
    const bar = document.createElementNS(ns, "rect"),
      barHeight = Math.min(rainHeight, Math.max(0, (d.precipitation_probability || 0) * rainHeight / 100));
    bar.setAttribute("x", x(i) - rainWidth / 2);
    bar.setAttribute("y", baselineY - barHeight);
    bar.setAttribute("width", rainWidth);
    bar.setAttribute("class", "chart-precipitation-bar");
    // Keep the shoulders visible on narrow bars and on low, nonzero readings.
    bar.setAttribute("rx", Math.min(2, rainWidth / 6, barHeight / 6));
    bar.setAttribute("height", barHeight);
    const probability = Number.isFinite(d.precipitation_probability) ? d.precipitation_probability : 0;
    const color = probability >= 75 ? "#1d4ed8" : probability >= 50 ? "#3b82f6" : probability >= 20 ? "#60a5fa" : "#93c5fd";
    bar.setAttribute("fill", color);
    if (has("precipitation_probability")) svg.append(bar);
    const dateField = hourly ? "time" : "date";
    const date = hourly ? formatWallTime(d.time, true) :
      new Date(`${d.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "short" });
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", x(i));
    label.setAttribute("y", height - 9);
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("fill", "currentColor");
    label.setAttribute("font-size", axisFontSize);
    label.textContent = [has(dateField) ? date : "", has("icon") ? icon(d.icon) : ""].filter(Boolean).join(" ");
    if (label.textContent) {
      label.classList.add("chart-time-label");
      svg.append(label);
      timeLabels.push({ label, index: i });
    }
    const hit = document.createElementNS(ns, "rect"),
      tipText = [has(dateField) ? date : `${hourly ? "Hour" : "Day"} ${i + 1}`,
        ...(has("icon") && d.icon ? [d.icon.replaceAll("-", " ")] : []),
        ...series.map(([key]) => `${key} ${display(d[key], "°")}`),
        ...(has("precipitation_probability") ? [`precipitation ${display(d.precipitation_probability, "%")}`] : []),
      ].join(", ");
    const hitLeft = Math.max(axisLeft, x(i) - hitRadius);
    hit.setAttribute("x", hitLeft);
    hit.setAttribute("y", "0");
    hit.setAttribute("width", x(i) + hitRadius - hitLeft);
    hit.setAttribute("height", height - 20);
    hit.setAttribute("fill", "transparent");
    hit.setAttribute("tabindex", !fitted || i === current ? "0" : "-1");
    hit.dataset.point = i;
    if (fitted) hit.setAttribute("role", "img");
    hit.setAttribute("class", "chart-hit");
    hit.setAttribute("aria-label", tipText);
    hit.dataset.tooltip = tipText;
    if (fitted) hit.addEventListener("focus", () => {
      svg.querySelector('.chart-hit[tabindex="0"]')?.setAttribute("tabindex", "-1");
      hit.setAttribute("tabindex", "0");
    });
    svg.append(hit);
  });
  const hits = svg.querySelectorAll(".chart-hit");
  svg.addEventListener("keydown", event => {
    const index = Number(event.target.dataset.point);
    if (!Number.isInteger(index)) return;
    let next;
    switch (event.key) {
      case "ArrowLeft": next = Math.max(0, index - 1); break;
      case "ArrowRight": next = Math.min(hits.length - 1, index + 1); break;
      case "Home": if (fitted) next = 0; break;
      case "End": if (fitted) next = hits.length - 1; break;
    }
    if (next == null) return;
    event.preventDefault();
    hits[next].focus();
  });
  target.replaceChildren(svg);
  // Measure the rendered strings so clock format and emoji width both count.
  const labelWidths = timeLabels.map(({ label }) => label.getComputedTextLength());
  const widest = labelWidths.reduce((max, length) => Math.max(max, length), 0);
  const labelStep = Math.max(1, Math.ceil((widest + 6) / spacing));
  timeLabels.forEach(({ label, index }, position) => {
    const halfWidth = labelWidths[position] / 2;
    if (index % labelStep || x(index) - halfWidth < 4 || x(index) + halfWidth > width - 4) label.remove();
  });
  if (focused != null) hits[current].focus({ preventScroll: fitted });
}
