(() => {
  const ns = 'http://www.w3.org/2000/svg';
  const paths = {
    wind: '<circle cx="16" cy="16" r="13"/><path d="M16 4v2M16 26v2M4 16h2M26 16h2"/><g class="wind-needle"><path d="M16 7l3 9h-6z" fill="currentColor"/><path d="M13 16h6l-3 9z"/></g>',
    sunrise: '<path stroke-width="1.8" d="M16 3.5v3M7.5 7.5l2.1 2.1M24.5 7.5l-2.1 2.1M3.8 16h2.7M28.2 16h-2.7"/><path stroke-width="1.9" d="M9 21a7 7 0 0 1 14 0M3.5 21h9.3M19.2 21h9.3"/><polygon points="16,17.2 18.9,22.5 13.1,22.5" fill="currentColor" stroke="none"/>',
    sunset: '<path stroke-width="1.8" d="M16 3.5v3M7.5 7.5l2.1 2.1M24.5 7.5l-2.1 2.1M3.8 16h2.7M28.2 16h-2.7"/><path stroke-width="1.9" d="M9 21a7 7 0 0 1 14 0M3.5 21h9.3M19.2 21h9.3"/><polygon points="13.1,19.1 18.9,19.1 16,24.4" fill="currentColor" stroke="none"/>',
    humidity: '<path d="M16 3C13 8 7 14 7 20a9 9 0 0 0 18 0C25 14 19 8 16 3z"/><path d="M11 21a5 5 0 0 0 5 5"/>',
    uv: '<defs><linearGradient id="hero-uv-gradient" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#818cf8"/><stop offset="1" stop-color="#a855f7"/></linearGradient></defs><g stroke="url(#hero-uv-gradient)"><rect x="4" y="9" width="24" height="20" rx="4"/><path d="M8 5 7 3m9 2V2m8 3 1-2M2 11h2m24 0h2"/></g><text x="16" y="23" text-anchor="middle" stroke="none" fill="url(#hero-uv-gradient)" font-size="10" font-weight="700">UV</text>',
    feels: '<path d="M13 19V7a3 3 0 0 1 6 0v12a6 6 0 1 1-6 0z"/><path d="M16 11v12"/><circle cx="16" cy="24" r="2"/>',
    visibility: '<path d="M2 16s5-8 14-8 14 8 14 8-5 8-14 8S2 16 2 16z"/><circle cx="16" cy="16" r="4"/>',
  };
  function svg(markup, cls) {
    const node = document.createElementNS(ns, 'svg');
    node.setAttribute('viewBox', '0 0 32 32');
    node.setAttribute('aria-hidden', 'true');
    node.setAttribute('class', cls);
    node.innerHTML = markup;
    return node;
  }
  function weatherIcon(name) {
    const code = String(name || '').toLowerCase();
    const sun = '<circle cx="12" cy="12" r="5" fill="#facc15" stroke="#facc15"/><path d="M12 2v3M2 12h3M5 5l2 2M19 5l-2 2M3 20l3-2" stroke="#facc15"/>';
    const moon = '<path d="M17 4a8 8 0 1 0 6 13A8 8 0 0 1 17 4z" fill="#d9e4ff" stroke="#d9e4ff"/>';
    const cloud = '<path d="M7 24a5 5 0 0 1 1-10 8 8 0 0 1 15 2 4 4 0 0 1 0 8z" fill="#f4f7ff" stroke="#8797a9"/>';
    const rain = '<path d="M11 26l-1 3m7-3-1 3m7-3-1 3" stroke="#60a5fa"/>';
    const snow = '<path d="M11 27h.1m6 0h.1m6 0h.1" stroke="#93c5fd" stroke-width="3" stroke-linecap="round"/>';
    const clear = code.includes('clear');
    const night = code.includes('night');
    let markup = clear || code.includes('partly') ? (night ? moon : sun) : '';
    if (!clear) markup += cloud;
    if (/rain|showers|thunder/.test(code)) markup += rain;
    if (/snow|sleet|hail/.test(code)) markup += snow;
    return svg(markup, 'hero-weather-svg');
  }
  function metric(parent, type, value, label, angle) {
    const div = document.createElement('div');
    div.className = `metric metric-${type}`;
    div.tabIndex = 0;
    div.title = label;
    div.setAttribute('aria-label', label);
    const image = svg(paths[type], 'metric-icon');
    if (type === 'wind' && Number.isFinite(angle)) {
      image.querySelector('.wind-needle').setAttribute('transform', `rotate(${angle} 16 16)`);
    }
    const text = document.createElement('span');
    text.className = 'metric-value';
    text.textContent = value;
    div.append(image, text);
    parent.append(div);
  }
  window.dweatherHero = { weatherIcon, metric };
})();
