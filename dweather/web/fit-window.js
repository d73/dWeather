/* Fit profile charts after measuring the content that must keep its natural height. */
window.dweatherFit = (() => {
  const shell = document.querySelector(".layout");
  const main = shell.querySelector("main");
  const sidebar = shell.querySelector("#city-sidebar");
  const dashboard = main.querySelector("#dashboard");
  const footer = main.querySelector("footer");
  const viewport = window.visualViewport;
  const minChartWidth = 260;
  let roots = [], frame = 0, sized = [];

  function clearSizes() {
    for (const [style, property, value, priority] of sized) {
      if (value) style.setProperty(property, value, priority);
      else style.removeProperty(property);
    }
    sized = [];
  }

  function setSize(element, property, value) {
    const style = element.style;
    sized.push([style, property, style.getPropertyValue(property), style.getPropertyPriority(property)]);
    style.setProperty(property, value);
  }

  function measure(branch) {
    const { element, grid, branches, node } = branch;
    const box = element.getBoundingClientRect();
    if (!grid) {
      const chart = node.presentation === "chart" && element.querySelector(".chart:has(svg)");
      return { ...branch, height: box.height, chart,
        readable: !chart || chart.getBoundingClientRect().width >= minChartWidth };
    }

    const children = branches.map(measure);
    const hasChart = children.some(child => child.chart);
    // Wrapped columns keep their normal responsive layout, with document scrolling.
    const firstTop = branches[0].element.getBoundingClientRect().top;
    const wrapped = node.columns && branches.some(child => child.element.getBoundingClientRect().top !== firstTop);
    return { ...branch, height: box.height, children, chart: hasChart,
      overhead: box.height - grid.getBoundingClientRect().height,
      readable: !wrapped && children.every(child => child.readable) };
  }

  function rowHeights(children, space) {
    const heights = children.map(child => child.height);
    const available = space - children.reduce((total, child) => total + (child.chart ? 0 : child.height), 0);
    const charts = children.map((child, index) => ({ ...child, index })).filter(child => child.chart);
    if (charts.length === 1 && charts[0].grid) {
      heights[charts[0].index] = available;
      return heights;
    }
    const budgets = charts.map(child => Math.max(child.height, child.node.default_size_px ??
      (child.node.default_size_percent ?? 0) * available / 100));
    let extra = available - budgets.reduce((total, height) => total + height, 0);
    if (extra < 0) {
      const floor = charts.reduce((total, child) => total + child.height, 0);
      const scale = (available - floor) / (available - floor - extra);
      charts.forEach((child, index) => {
        budgets[index] = child.height + (budgets[index] - child.height) * Math.max(0, scale);
      });
      extra = 0;
    }
    const weighted = charts.filter(({ node }) => node.default_size_px == null && node.default_size_percent == null);
    const totalWeight = weighted.reduce((total, child) => total + (child.node.default_size_weight ?? 1), 0);
    charts.forEach((child, index) => { heights[child.index] = budgets[index]; });
    for (const child of weighted) heights[child.index] += extra * (child.node.default_size_weight ?? 1) / totalWeight;
    return heights;
  }

  function allocate(branch, height) {
    if (!branch.chart) return;
    if (!branch.grid) {
      const chartHeight = branch.chart.getBoundingClientRect().height + Math.max(0, height - branch.height);
      setSize(branch.chart, "height", Math.floor(chartHeight) + "px");
      return;
    }
    const space = height - branch.overhead;
    if (branch.node.columns) {
      for (const child of branch.children) allocate(child, space);
      return;
    }
    const gap = parseFloat(getComputedStyle(branch.grid).rowGap) * (branch.children.length - 1);
    const heights = rowHeights(branch.children, space - gap);
    setSize(branch.grid, "grid-template-rows", heights.map(value => value + "px").join(" "));
    branch.children.forEach((child, index) => allocate(child, heights[index]));
  }

  function fit() {
    frame = 0;
    const page = document.scrollingElement;
    const scrollTop = page.scrollTop;
    const scrollLeft = page.scrollLeft;
    const footerBottom = () => footer.getBoundingClientRect().bottom + page.scrollTop;
    clearSizes();
    const height = viewport?.height ?? window.innerHeight;
    const width = Math.floor(viewport?.width ?? window.innerWidth);
    let fits = roots.length > 0 && !dashboard.hidden && !shell.classList.contains("profile-sidebar-stacked") &&
      width >= 901 && (viewport?.scale ?? 1) === 1;

    shell.classList.toggle("window-fit", fits);
    if (fits) {
      const branches = roots.map(measure);
      const spare = height - footerBottom();
      fits = branches.some(branch => branch.chart) && branches.every(branch => branch.readable) &&
        spare >= 0 && sidebar.scrollHeight <= sidebar.clientHeight && sidebar.scrollWidth <= sidebar.clientWidth &&
        page.scrollWidth <= page.clientWidth;
      if (fits) {
        // Native page zoom can round the allocated tracks up to a device pixel.
        const growth = Math.max(0, Math.floor(spare) - 1);
        for (const branch of branches) allocate(branch, branch.height + growth);
        fits = footerBottom() <= height && page.scrollHeight <= page.clientHeight &&
          page.scrollWidth <= page.clientWidth;
      }
    }
    if (!fits) {
      shell.classList.remove("window-fit");
      clearSizes();
    }
    for (const chart of dashboard.querySelectorAll(".chart")) resizeWeatherChart(chart, fits);
    // Measuring the shorter candidate can clamp the scroll position even if
    // the candidate is rejected. Restore it after the fallback has its full size.
    if (!fits && (page.scrollTop !== scrollTop || page.scrollLeft !== scrollLeft)) {
      page.scrollTo({ top: scrollTop, left: scrollLeft, behavior: "instant" });
    }
  }

  function schedule() {
    if (roots.length && !frame) frame = requestAnimationFrame(fit);
  }

  // Watch content updates, excluding SVG geometry and fit's own style writes.
  const observer = new MutationObserver(records => {
    if (records.some(({ target }) => !target.parentElement?.closest("svg") && !target.closest?.("svg"))) schedule();
  });
  window.addEventListener("resize", schedule);
  viewport?.addEventListener("resize", schedule);
  document.fonts.ready.then(schedule);
  sidebar.addEventListener("transitionend", schedule);

  return {
    configure(branches) {
      roots = branches;
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      observer.disconnect();
      clearSizes();
      shell.classList.remove("window-fit");
      shell.classList.toggle("window-fit-profile", roots.length > 0);
      if (!roots.length) return;
      for (const target of [dashboard, footer, sidebar]) {
        observer.observe(target, { subtree: true, childList: true, characterData: true, attributes: true,
          attributeFilter: ["hidden", "class"] });
      }
      schedule();
    },
    schedule,
  };
})();
