(() => {
  let mode = "system";
  try {
    const saved = localStorage.getItem("dweather-theme");
    if (["light", "dark", "system"].includes(saved)) mode = saved;
  } catch {
    /* Use the system preference when browser storage is unavailable. */
  }
  const light =
    mode === "light" ||
    (mode === "system" && matchMedia("(prefers-color-scheme: light)").matches);
  document.documentElement.dataset.initialTheme = light ? "light" : "dark";
})();
