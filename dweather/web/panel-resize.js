(() => {
  const dashboard = document.querySelector('#dashboard');
  const bottom = dashboard.querySelector('.bottom');
  const cards = [...bottom.children];
  const [hero, hours] = [...dashboard.children].filter(el => el.matches('section.panel'));
  const prefix = 'dweather-panel-resize:';
  // Discard offsets introduced after the restored version.
  try { localStorage.removeItem(prefix + 'forecast-offset'); localStorage.removeItem(prefix + 'forecast-offset-v2'); } catch {}
  const load = key => { try { return JSON.parse(localStorage.getItem(prefix + key)); } catch { return null; } };
  const save = (key, value) => { try { localStorage.setItem(prefix + key, JSON.stringify(value)); } catch {} };
  const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
  function contentWidth(panel) {
    const clone = panel.cloneNode(true);
    Object.assign(clone.style, { position:'fixed', visibility:'hidden', width:'max-content', maxWidth:'none', height:'auto', left:'-10000px' });
    document.body.append(clone);
    const width = Math.max(clone.scrollWidth, clone.getBoundingClientRect().width);
    clone.remove();
    return width;
  }
  const placements = [];
  const pendingRestore = [];
  function placeHandles() {
    if (dashboard.getBoundingClientRect().width > 0) {
      while (pendingRestore.length) pendingRestore.shift()();
    }
    for (const place of placements) place();
  }
  function handle(label, orientation) {
    const node = document.createElement('div');
    node.className = `panel-resize-handle panel-resize-${orientation}`;
    node.tabIndex = 0;
    node.setAttribute('role', 'separator');
    node.setAttribute('aria-orientation', orientation);
    node.setAttribute('aria-label', label);
    node.title = 'Drag to resize';
    return node;
  }
  function bind(node, orientation, start, adjust, measure) {
    let initial, origin, before;
    const report = previous => {
      const after = measure();
      if (previous !== after) {
        const panel = node.getAttribute('aria-label');
        window.dweatherUsage?.record("panel.resize", JSON.stringify({ panel, before: previous, after, unit: "px" }));
      }
    };
    node.addEventListener('dblclick', () => {
      const previous = measure();
      setTimeout(() => report(previous), 0);
    }, { capture: true });
    node.addEventListener('pointerdown', event => {
      if (event.button !== 0) return;
      before = measure();
      initial = start(); origin = orientation === 'horizontal' ? event.clientY : event.clientX;
      node.setPointerCapture(event.pointerId); event.preventDefault();
    });
    node.addEventListener('pointermove', event => {
      if (initial == null) return;
      const current = orientation === 'horizontal' ? event.clientY : event.clientX;
      adjust(initial + current - origin);
    });
    const stop = () => {
      if (initial != null) report(before);
      initial = null;
    };
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) node.addEventListener(type, stop);
    node.addEventListener('keydown', event => {
      const negative = orientation === 'horizontal' ? 'ArrowUp' : 'ArrowLeft';
      const positive = orientation === 'horizontal' ? 'ArrowDown' : 'ArrowRight';
      if (event.key !== negative && event.key !== positive) return;
      const previous = measure();
      adjust(start() + (event.key === negative ? -10 : 10));
      report(previous);
      event.preventDefault();
    });
  }
  for (const [name, panel] of [['current', hero], ['hourly', hours], ['bottom', bottom]]) {
    if (!panel) continue;
    const edge = handle(`Resize ${name} panel height`, 'horizontal');
    panel.classList.add('dashboard-resizable'); dashboard.append(edge);
    placements.push(() => {
      const rect = panel.getBoundingClientRect(), parent = dashboard.getBoundingClientRect();
      const next = panel === hero ? hours : panel === hours ? bottom : null;
      const gap = next ? Math.max(0, next.getBoundingClientRect().top - rect.bottom) : 14;
      edge.style.top = `${rect.bottom - parent.top + Math.max(0, (gap - edge.offsetHeight) / 2)}px`;
      edge.style.left = `${rect.left - parent.left + 8}px`;
      edge.style.width = `${Math.max(0, rect.width - 16)}px`;
    });
    const set = value => {
      const height = clamp(Math.round(value), 60, 1400);
      const beforeWidth = document.documentElement.scrollWidth, beforeHeight = document.documentElement.scrollHeight;
      const oldHeight = panel.style.height, oldBottom = panel.style.getPropertyValue('--bottom-height');
      const hadHeight = panel.classList.contains('user-height');
      panel.classList.add('user-height');
      if (panel === bottom) panel.style.setProperty('--bottom-height', `${height}px`);
      else panel.style.height = `${height}px`;
      for (const place of placements) place();
      if (document.documentElement.scrollHeight > beforeHeight || document.documentElement.scrollWidth > beforeWidth) {
        panel.style.height = oldHeight;
        if (oldBottom) panel.style.setProperty('--bottom-height', oldBottom); else panel.style.removeProperty('--bottom-height');
        if (!hadHeight) panel.classList.remove('user-height');
        for (const place of placements) place();
        return false;
      }
      edge.setAttribute('aria-valuenow', String(height)); save(name, height); return true;
    };
    const height = () => Math.round(panel.getBoundingClientRect().height);
    bind(edge, 'horizontal', () => panel.getBoundingClientRect().height, set, height);
    edge.addEventListener('dblclick', () => {
      const previous = panel.getBoundingClientRect().height;
      const oldHeight = panel.style.height, oldBottom = panel.style.getPropertyValue('--bottom-height');
      const hadHeight = panel.classList.contains('user-height');
      panel.classList.remove('user-height'); panel.style.height = 'auto'; panel.style.removeProperty('--bottom-height');
      const natural = Math.max(panel.scrollHeight, panel.getBoundingClientRect().height);
      panel.style.height = oldHeight;
      if (oldBottom) panel.style.setProperty('--bottom-height', oldBottom);
      if (hadHeight) panel.classList.add('user-height');
      if (!set(natural) && natural > previous) {
        let low = Math.floor(previous), high = Math.ceil(natural);
        while (high - low > 1) {
          const middle = Math.floor((low + high) / 2);
          if (set(middle)) low = middle; else high = middle;
        }
      }
    });
    const saved = load(name);
    if (typeof saved === 'number' && Number.isFinite(saved)) pendingRestore.push(() => set(saved));
  }
  let weights = load('columns');
  if (!Array.isArray(weights) || weights.length !== 3 || weights.some(v => !Number.isFinite(v) || v <= 0)) weights = [1, 1.35, .85];
  function setWeights() { weights.forEach((v, i) => bottom.style.setProperty(`--panel-col-${i}`, `${v}fr`)); bottom.classList.add('resized-columns'); save('columns', weights); }
  cards.slice(0, 2).forEach((card, index) => {
    const edge = handle(`Resize ${index === 0 ? 'daily forecast' : 'chart'} width`, 'vertical');
    bottom.append(edge);
    placements.push(() => {
      const rect = card.getBoundingClientRect(), next = cards[index + 1].getBoundingClientRect();
      const parent = bottom.getBoundingClientRect();
      edge.style.left = `${(rect.right + next.left) / 2 - parent.left - edge.offsetWidth / 2}px`;
    });
    let total, sum;
    const start = () => { const a = cards[index].getBoundingClientRect().width, b = cards[index + 1].getBoundingClientRect().width; total = a + b; sum = weights[index] + weights[index + 1]; return a; };
    const adjust = value => {
      if (total <= 0) return;
      const minimum = Math.min(120, total / 3);
      const ratio = clamp(value, minimum, total - minimum) / total;
      const previous = [...weights], beforeWidth = document.documentElement.scrollWidth, beforeHeight = document.documentElement.scrollHeight;
      weights[index] = sum * ratio; weights[index + 1] = sum * (1 - ratio); setWeights();
      if (document.documentElement.scrollWidth > beforeWidth || document.documentElement.scrollHeight > beforeHeight) { weights = previous; setWeights(); return; }
      edge.setAttribute('aria-valuenow', String(Math.round(ratio * 100)));
    };
    bind(edge, 'vertical', start, adjust, () => Math.round(card.getBoundingClientRect().width));
    edge.addEventListener('dblclick', () => { start(); adjust(contentWidth(card)); });
  });
  if (load('columns')) setWeights();
  const observer = new ResizeObserver(placeHandles);
  [dashboard, hero, hours, bottom, ...cards].filter(Boolean).forEach(node => observer.observe(node));
  window.addEventListener('resize', placeHandles);
  placeHandles();
  const tray = document.querySelector('#warning-tray'), sidebar = document.querySelector('#city-sidebar');
  if (tray && sidebar) {
    const grip = handle('Resize warnings and notices height', 'horizontal');
    grip.className = 'warning-resize'; tray.before(grip);
    const maxHeight = () => Math.max(80, sidebar.clientHeight - 260);
    const set = value => { const height = clamp(Math.round(value), 80, maxHeight()); tray.style.setProperty('--warning-height', `${height}px`); grip.setAttribute('aria-valuenow', String(height)); save('warnings', height); };
    const height = () => Math.round(tray.getBoundingClientRect().height);
    bind(grip, 'horizontal', () => -tray.getBoundingClientRect().height, value => set(-value), height);
    grip.addEventListener('dblclick', () => set(tray.scrollHeight));
    const saved = load('warnings'); if (typeof saved === 'number' && Number.isFinite(saved)) set(saved);
    window.addEventListener('resize', () => { const saved = load('warnings'); if (typeof saved === 'number' && Number.isFinite(saved)) set(saved); });
  }
})();
