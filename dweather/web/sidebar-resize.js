(() => {
  const layout = document.querySelector('.layout');
  const handle = document.querySelector('#sidebar-resize');
  const key = 'dweather-sidebar-width';
  const minimum = 240;
  const defaultWidth = 340;
  let preferred = defaultWidth;
  try {
    const saved = Number(localStorage.getItem(key));
    if (Number.isFinite(saved) && saved >= minimum && saved <= 600) preferred = saved;
  } catch { /* The default still works when storage is unavailable. */ }

  const maximum = () => Math.max(minimum, Math.min(600, window.innerWidth - 320));
  const clamp = width => Math.max(minimum, Math.min(maximum(), width));
  function apply() {
    const width = clamp(preferred);
    layout.style.setProperty('--sidebar-width', `${width}px`);
    handle.setAttribute('aria-valuemin', String(minimum));
    handle.setAttribute('aria-valuemax', String(maximum()));
    handle.setAttribute('aria-valuenow', String(width));
  }
  function setWidth(width) {
    preferred = clamp(Math.round(width));
    apply();
    try { localStorage.setItem(key, String(preferred)); } catch { /* Resizing still works for this page. */ }
  }
  function contentWidth(element) {
    const clone = element.cloneNode(true);
    clone.removeAttribute('id');
    clone.querySelectorAll('[id]').forEach(el => el.removeAttribute('id'));
    Object.assign(clone.style, { position: 'fixed', visibility: 'hidden', width: 'max-content', maxWidth: 'none', left: '-10000px' });
    document.body.append(clone);
    const width = Math.max(clone.scrollWidth, clone.getBoundingClientRect().width);
    clone.remove();
    return width;
  }
  function reportResize(before) {
    if (before !== preferred) {
      window.dweatherUsage?.record("panel.resize", JSON.stringify({ panel: "city sidebar", before, after: preferred, unit: "px" }));
    }
  }
  handle.addEventListener('dblclick', () => {
    const before = preferred;
    const sidebar = document.querySelector('#city-sidebar');
    const sidebarWidth = contentWidth(sidebar);
    // setWidth reserves the existing minimum space for the main dashboard.
    setWidth(sidebarWidth);
    reportResize(before);
  });
  let dragging = false, pointerStart = 0, widthStart = 0, preferredStart = 0;
  handle.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    dragging = true;
    preferredStart = preferred;
    pointerStart = event.clientX;
    widthStart = Number(handle.getAttribute('aria-valuenow'));
    handle.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  handle.addEventListener('pointermove', event => {
    if (dragging) setWidth(widthStart + event.clientX - pointerStart);
  });
  const stop = () => {
    if (dragging) reportResize(preferredStart);
    dragging = false;
  };
  handle.addEventListener('pointerup', stop);
  handle.addEventListener('pointercancel', stop);
  handle.addEventListener('lostpointercapture', stop);
  handle.addEventListener('keydown', event => {
    const before = preferred;
    const current = Number(handle.getAttribute('aria-valuenow'));
    if (event.key === 'ArrowLeft') setWidth(current - 10);
    else if (event.key === 'ArrowRight') setWidth(current + 10);
    else if (event.key === 'Home') setWidth(minimum);
    else if (event.key === 'End') setWidth(maximum());
    else return;
    reportResize(before);
    event.preventDefault();
  });
  window.addEventListener('resize', apply);
  apply();
})();
