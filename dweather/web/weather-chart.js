/* Render the weather chart and its accessible readouts. */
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
  target.replaceChildren();
  if (!readings.length) return;
  const ns = "http://www.w3.org/2000/svg",
    svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 400 230");
  svg.setAttribute("role", "group");
  svg.setAttribute(
    "aria-label",
    `${readings.length}-${hourly ? "hour" : "day"} forecast chart`,
  );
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
  const span = 3 * step,
    spacing = 332 / Math.max(1, readings.length - 1),
    x = (i) => 48 + i * spacing,
    y = (value) => 135 - ((value - min) * 115) / span;
  const hitRadius = Math.min(18, spacing / 2);
  const rainWidth = Math.min(10, spacing * 0.75);
  const labelStep = hourly ? Math.ceil(readings.length / 10) : 1;
  const unit = document.createElementNS(ns, "text");
  unit.setAttribute("x", "38");
  unit.setAttribute("y", "11");
  unit.setAttribute("text-anchor", "end");
  unit.setAttribute("fill", "currentColor");
  unit.setAttribute("font-size", "10");
  unit.setAttribute("class", "chart-temperature-unit");
  unit.textContent = units === "metric" ? "°C" : "°F";
  if (series.length) svg.append(unit);
  for (let i = 3; series.length && i >= 0; i--) {
    const value = min + i * step,
      grid = document.createElementNS(ns, "line"),
      label = document.createElementNS(ns, "text");
    grid.setAttribute("x1", "44");
    grid.setAttribute("x2", "388");
    grid.setAttribute("y1", String(y(value)));
    grid.setAttribute("y2", String(y(value)));
    grid.setAttribute("stroke", "currentColor");
    grid.setAttribute("stroke-opacity", "0.18");
    grid.setAttribute("stroke-dasharray", "3 3");
    svg.append(grid);
    label.setAttribute("x", "38");
    label.setAttribute("y", String(y(value) + (i === 3 ? 6 : 4)));
    label.setAttribute("text-anchor", "end");
    label.setAttribute("fill", "currentColor");
    label.setAttribute("font-size", "10");
    label.setAttribute("class", "chart-temperature-tick");
    label.textContent = `${Number(value.toFixed(2))}°`;
    svg.append(label);
  }
  const baseline = document.createElementNS(ns, "line");
  baseline.setAttribute("x1", "44");
  baseline.setAttribute("x2", "388");
  baseline.setAttribute("y1", "200");
  baseline.setAttribute("y2", "200");
  baseline.setAttribute("stroke", "currentColor");
  baseline.setAttribute("stroke-opacity", "0.25");
  if (has("precipitation_probability")) svg.append(baseline);
  const rain = document.createElementNS(ns, "g"),
    drop = document.createElementNS(ns, "path");
  rain.setAttribute("role", "img");
  rain.setAttribute("transform", "translate(0 5.5)");
  rain.setAttribute("tabindex", "0");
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
      point.setAttribute("r", "3");
      point.setAttribute("fill", color);
      svg.append(point);
    });
  }
  readings.forEach((d, i) => {
    const bar = document.createElementNS(ns, "rect"),
      height = Math.min(
        30,
        Math.max(0, (d.precipitation_probability || 0) * 0.3),
      );
    bar.setAttribute("x", x(i) - rainWidth / 2);
    bar.setAttribute("y", 200 - height);
    bar.setAttribute("width", rainWidth);
    bar.setAttribute("class", "chart-precipitation-bar");
    bar.setAttribute("rx", "2");
    bar.setAttribute("height", height);
    const probability = Number.isFinite(d.precipitation_probability) ? d.precipitation_probability : 0;
    const color = probability >= 75 ? "#1d4ed8" : probability >= 50 ? "#3b82f6" : probability >= 20 ? "#60a5fa" : "#93c5fd";
    bar.setAttribute("fill", color);
    if (has("precipitation_probability")) svg.append(bar);
    const dateField = hourly ? "time" : "date";
    const date = hourly ? formatWallTime(d.time, true) :
      new Date(`${d.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "short" });
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", x(i));
    label.setAttribute("y", "221");
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("fill", "currentColor");
    label.setAttribute("font-size", "10");
    label.textContent = [has(dateField) ? date : "", has("icon") ? icon(d.icon) : ""].filter(Boolean).join(" ");
    if (label.textContent && i % labelStep === 0) svg.append(label);
    const hit = document.createElementNS(ns, "rect"),
      tipText = [has(dateField) ? date : `${hourly ? "Hour" : "Day"} ${i + 1}`,
        ...(has("icon") && d.icon ? [d.icon.replaceAll("-", " ")] : []),
        ...series.map(([key]) => `${key} ${display(d[key], "°")}`),
        ...(has("precipitation_probability") ? [`precipitation ${display(d.precipitation_probability, "%")}`] : []),
      ].join(", ");
    const hitLeft = Math.max(44, x(i) - hitRadius);
    hit.setAttribute("x", hitLeft);
    hit.setAttribute("y", "0");
    hit.setAttribute("width", x(i) + hitRadius - hitLeft);
    hit.setAttribute("height", "210");
    hit.setAttribute("fill", "transparent");
    hit.setAttribute("tabindex", "0");
    hit.setAttribute("class", "chart-hit");
    hit.setAttribute("aria-label", tipText);
    hit.dataset.tooltip = tipText;
    hit.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const items = [...svg.querySelectorAll(".chart-hit")];
      const next = items.indexOf(hit) + (event.key === "ArrowRight" ? 1 : -1);
      items[Math.max(0, Math.min(items.length - 1, next))]?.focus();
    });
    svg.append(hit);
  });
  target.append(svg);
}
