window.dweatherUsage = (() => {
  const storageKey = "dweather-pending-usage";
  let queue = [];
  try {
    queue = JSON.parse(sessionStorage.getItem(storageKey) || "[]").slice(-50);
  } catch {
    // A tab can still report events when browser storage is unavailable.
  }
  function persist() {
    try { sessionStorage.setItem(storageKey, JSON.stringify(queue)); } catch {}
  }
  let token = "", sending = false;
  async function flush() {
    if (!token || sending || !queue.length) return;
    sending = true;
    try {
      let refreshed = false;
      while (queue.length) {
        const entry = queue[0];
        const response = await fetch("/api/usage", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-dWeather-Session": token },
          body: JSON.stringify(entry),
          keepalive: true,
        });
        if (response.status === 403 && !refreshed) {
          refreshed = true;
          const bootstrap = await fetch("/api/bootstrap");
          if (bootstrap.ok) {
            const { token: currentToken } = await bootstrap.json();
            if (currentToken && currentToken !== token) {
              token = currentToken;
              continue;
            }
          }
        }
        if (!response.ok) break;
        if (queue[0] === entry) queue.shift();
        persist();
      }
    } catch {
      // Keep pending entries in this tab until a later successful request.
    } finally {
      sending = false;
    }
  }
  function record(event, detail) {
    if (queue.length === 50) queue.shift();
    queue.push({ event, detail: String(detail).slice(0, 3500), timestamp: new Date().toISOString() });
    persist();
    void flush();
  }
  window.addEventListener("online", flush);
  window.addEventListener("error", event => {
    const resource = event.target?.src || event.target?.href;
    if (event.message || resource) {
      record("ui.error", event.error?.stack || event.message || `Resource did not load: ${resource}`);
    }
  }, true);
  window.addEventListener("unhandledrejection", event => {
    record("ui.error", event.reason?.stack || event.reason);
  });
  return { record, flush, connect(value) { token = value; void flush(); } };
})();

