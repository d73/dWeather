(() => {
  const byId = (id) => document.getElementById(`sun-sky-${id}`);
  const pressureCard = document.querySelector('.sun-sky-pressure-card');
  const pressureTooltip = pressureCard.title;
  let weather = null, units = 'imperial', stale = false, observedAt = null;
  const valid = (value) => typeof value === 'number' && Number.isFinite(value);
  const duration = (seconds, padHours = false) => {
    const minutes = Math.max(0, Math.ceil(seconds / 60));
    const hours = String(Math.floor(minutes / 60));
    return `${padHours ? hours.padStart(2, '0') : hours}h ${String(minutes % 60).padStart(2, '0')}m`;
  };
  function moonName(phase) {
    if (phase < 0.03 || phase >= 0.97) return 'New moon';
    if (phase < 0.22) return 'Waxing crescent';
    if (phase < 0.28) return 'First quarter';
    if (phase < 0.47) return 'Waxing gibbous';
    if (phase < 0.53) return 'Full moon';
    if (phase < 0.72) return 'Waning gibbous';
    if (phase < 0.78) return 'Last quarter';
    return 'Waning crescent';
  }
  const moonDescriptions = {
    'New moon': "The Moon's sunlit side faces mostly away from Earth.",
    'Waxing crescent': 'Less than half of the Moon is lit; the bright portion is growing.',
    'First quarter': 'About half of the Moon is lit; the bright portion is growing.',
    'Waxing gibbous': 'More than half of the Moon is lit; the bright portion is growing as the full moon approaches.',
    'Full moon': "The Moon's visible face is nearly fully lit.",
    'Waning gibbous': 'More than half of the Moon is lit; the bright portion is shrinking.',
    'Last quarter': 'About half of the Moon is lit; the bright portion is shrinking.',
    'Waning crescent': 'Less than half of the Moon is lit; the bright portion is shrinking.',
  };
  function update() {
    const current = weather?.current || {}, days = weather?.days || [];
    const now = Date.now() / 1000;
    const periods = days.filter((day) => valid(day.sunrise_epoch) && valid(day.sunset_epoch) && day.sunrise_epoch < day.sunset_epoch)
      .sort((a, b) => a.sunrise_epoch - b.sunrise_epoch);
    const active = periods.find((day) => day.sunrise_epoch <= now && now < day.sunset_epoch);
    const next = periods.find((day) => day.sunrise_epoch > now);
    const previous = periods.filter((day) => day.sunset_epoch <= now && now - day.sunset_epoch <= 86400).at(-1);
    const relevant = active || next || previous;
    byId('duration').textContent = relevant ? duration(relevant.sunset_epoch - relevant.sunrise_epoch, true) : '—';
    const nightStart = active || previous;
    const nightEnd = nightStart && periods.find((day) => day.sunrise_epoch > nightStart.sunset_epoch);
    const nightSeconds = nightEnd && nightEnd.sunrise_epoch - nightStart.sunset_epoch;
    byId('night').textContent = nightSeconds > 0 && nightSeconds <= 86400 ? duration(nightSeconds, true) : '—';
    const formatTime = typeof window.formatWallTime === 'function' ? window.formatWallTime : () => '—';
    byId('sunrise').textContent = relevant ? formatTime(relevant.sunrise) : '—';
    byId('sunset').textContent = relevant ? formatTime(relevant.sunset) : '—';
    const countdown = byId('countdown');
    const dot = byId('sun');
    const elapsed = byId('elapsed');
    const fill = byId('fill');
    if (active) {
      const fraction = Math.max(0, Math.min(1, (now - active.sunrise_epoch) / (active.sunset_epoch - active.sunrise_epoch)));
      const angle = Math.PI * (1 - fraction);
      dot.setAttribute('cx', String(120 + 100 * Math.cos(angle)));
      dot.setAttribute('cy', String(110 - 100 * Math.sin(angle)));
      const x = 120 + 100 * Math.cos(angle), y = 110 - 100 * Math.sin(angle);
      fill.setAttribute('d', fraction ? `M20 110 A100 100 0 0 1 ${x} ${y} L${x} 110 Z` : '');
      dot.removeAttribute('hidden');
      elapsed.style.strokeDasharray = `${fraction * 100} 100`;
      countdown.textContent = `${duration(active.sunset_epoch - now)} left until sunset`;
    } else {
      dot.setAttribute('hidden', '');
      fill.setAttribute('d', '');
      elapsed.style.strokeDasharray = '0 100';
      countdown.textContent = next ? `Nighttime · Sunrise in ${duration(next.sunrise_epoch - now)}` : 'Daylight unavailable';
    }
    if ((stale || (valid(observedAt) && now - observedAt > 86400)) && weather)
      countdown.textContent = `Cached · ${countdown.textContent}`;
    const dew = current.dew_point;
    byId('dew').textContent = valid(dew) ? `${Math.round(dew)}°` : '—';
    const dewF = units === 'metric' ? dew * 9 / 5 + 32 : dew;
    byId('comfort').textContent = !valid(dew) ? '' : dewF < 55 ? 'Dry' : dewF < 65 ? 'Comfortable' : 'Humid';
    const cloud = current.cloud_cover;
    const hasCloud = valid(cloud) && cloud >= 0 && cloud <= 100;
    byId('cloud').textContent = hasCloud ? `${Math.round(cloud)}%` : '-';
    const cloudFill = byId('cloud-fill');
    const fillHeight = hasCloud ? 14 * cloud / 100 : 0;
    cloudFill.setAttribute('y', String(19 - fillHeight));
    cloudFill.setAttribute('height', String(fillHeight));
    const pressure = current.pressure;
    pressureCard.title = (stale || (valid(observedAt) && now - observedAt > 86400)) && weather
      ? `Cached · ${pressureTooltip}` : pressureTooltip;
    byId('pressure').textContent = valid(pressure) && pressure > 0 ? `${Math.round(pressure)} hPa` : '—';
    const change = current.pressure_change_3h;
    const trend = byId('pressure-trend');
    if (valid(pressure) && pressure > 0 && valid(change)) {
      const rounded = Math.round(Math.abs(change) * 10) / 10;
      trend.textContent = rounded === 0 ? '→ 0 / ~3h' : `${change > 0 ? '↑' : '↓'} ${rounded} / ~3h`;
    } else {
      trend.textContent = 'Trend unavailable';
    }
    let moonDay = active || previous || next || days[0];
    if (weather?.timezone) {
      try {
        const localDate = new Intl.DateTimeFormat('sv-SE', {timeZone: weather.timezone}).format(now * 1000);
        moonDay = days.find((day) => day.date === localDate);
      } catch (error) {
        if (!(error instanceof RangeError)) throw error;
      }
    }
    const phase = moonDay?.moon_phase;
    const hasMoon = valid(phase) && phase >= 0 && phase <= 1;
    const phaseName = hasMoon ? moonName(phase) : null;
    byId('phase').textContent = phaseName || '—';
    byId('moon-metric').title = `${phaseName ? moonDescriptions[phaseName] : 'Moon phase unavailable.'} Illustration uses a northern-hemisphere orientation.`;
    const lit = byId('moon-lit');
    if (!hasMoon || phase < 0.001 || phase >= 0.999) lit.setAttribute('d', '');
    else {
      const waxing = phase <= 0.5, half = waxing ? phase : 1 - phase;
      const radius = Math.max(0.001, 9 * Math.abs(Math.cos(phase * Math.PI * 2)));
      const outerSweep = waxing ? 1 : 0;
      const innerSweep = (half < 0.25) === waxing ? 0 : 1;
      lit.setAttribute('d', `M12 3 A9 9 0 0 ${outerSweep} 12 21 A${radius} 9 0 0 ${innerSweep} 12 3 Z`);
    }
  }
  window.sunSky = { render(value, selectedUnits, isStale, updatedAt = null) {
    weather = value; units = selectedUnits; stale = isStale; observedAt = updatedAt; update();
  } };
  setInterval(() => { if (weather) update(); }, 60000);
})();
