"""Headless checks for the Sun & Sky card's time and data states."""

import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_sun_sky_day_night_missing_and_responsive():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    card = re.search(r'<section class="panel sun-sky".*?</section>', html, re.DOTALL).group()
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content(card)
        page.add_style_tag(content=(root / "style.css").read_text(encoding="utf-8"))
        page.add_style_tag(content=(root / "sun-sky.css").read_text(encoding="utf-8"))
        page.add_style_tag(content=(root / "typography.css").read_text(encoding="utf-8"))
        page.evaluate("window.formatWallTime = v => v ? v.slice(0, 5) : '—'")
        page.add_script_tag(content=(root / "sun-sky.js").read_text(encoding="utf-8"))
        page.evaluate("""() => {
            Date.now = () => 1700000000 * 1000;
            window.fixture = {current: {dew_point: 47, cloud_cover: 72, pressure: 1016}, days: [
                {sunrise_epoch: 1699996400, sunset_epoch: 1700003600, sunrise: '06:00:00',
                 sunset: '18:00:00', moon_phase: 0.25},
                {sunrise_epoch: 1700040000, sunset_epoch: 1700080000, moon_phase: 0.5}
            ]};
            sunSky.render(window.fixture, 'imperial', false);
        }""")
        assert "left until sunset" in page.locator("#sun-sky-countdown").inner_text()
        assert page.locator("#sun-sky-duration").inner_text() == "02h 00m"
        assert page.locator("#sun-sky-night").inner_text() == "10h 07m"
        assert page.locator(".sun-sky-solar #sun-sky-duration").count() == 1
        assert page.locator(".sun-sky-solar #sun-sky-night").count() == 1
        assert page.locator("#sun-sky-night").bounding_box()["y"] == page.locator("#sun-sky-duration").bounding_box()["y"]
        assert page.locator("#sun-sky-fill").get_attribute("d").startswith("M20 110 A100")
        page.evaluate("sunSky.render({...window.fixture, days: [window.fixture.days[0]]}, 'imperial', false)")
        assert page.locator("#sun-sky-night").inner_text() == "—"
        page.evaluate("sunSky.render(window.fixture, 'imperial', false)")
        assert not page.locator("#sun-sky-sun").evaluate("e => e.hasAttribute('hidden')")
        assert page.locator("#sun-sky-comfort").inner_text() == "Dry"
        assert page.locator("#sun-sky-comfort").evaluate("e => getComputedStyle(e).marginLeft") == "8px"
        assert page.locator("#sun-sky-pressure-trend").evaluate("e => getComputedStyle(e).marginLeft") == "8px"
        assert page.locator("#sun-sky-dew").bounding_box()["y"] > page.locator(".sun-sky-dew-card .sun-sky-metric-label").bounding_box()["y"]
        assert abs(page.locator("#sun-sky-dew").bounding_box()["y"] - page.locator("#sun-sky-comfort").bounding_box()["y"]) < 6
        assert page.locator("#sun-sky-phase").inner_text() == "First quarter"
        assert "bright portion is growing" in page.locator("#sun-sky-moon-metric").get_attribute("title")
        page.evaluate("""() => { window.fixture.days[0].moon_phase = 0.35;
            sunSky.render(window.fixture, 'imperial', false); }""")
        assert page.locator("#sun-sky-phase").inner_text() == "Waxing gibbous"
        assert "More than half" in page.locator("#sun-sky-moon-metric").get_attribute("title")
        page.evaluate("""() => { window.fixture.days[0].moon_phase = 0.65;
            sunSky.render(window.fixture, 'imperial', false); }""")
        assert "shrinking" in page.locator("#sun-sky-moon-metric").get_attribute("title")
        assert "muggier" in page.locator(".sun-sky-metric").filter(has_text="Dew point").get_attribute("title")
        assert "not necessarily rain" in page.locator(".sun-sky-metric").filter(has_text="Cloud cover").get_attribute("title")
        assert "Falling pressure" in page.locator(".sun-sky-metric").filter(has_text="Pressure").get_attribute("title")
        assert page.locator("#sun-sky-cloud").inner_text() == "72%"
        cloud_fill = page.locator("#sun-sky-cloud-fill")
        assert float(cloud_fill.get_attribute("height")) == pytest.approx(14 * 0.72)
        assert page.locator("#sun-sky-moon-lit").get_attribute("d")
        assert page.locator("#sun-sky-pressure-trend").inner_text() == "Trend unavailable"
        page.evaluate("""() => { window.fixture.current.pressure_change_3h = -2;
            sunSky.render(window.fixture, 'imperial', false); }""")
        assert page.locator("#sun-sky-pressure-trend").inner_text() == "↓ 2 / ~3h"
        assert page.locator("#sun-sky-pressure").bounding_box()["y"] > page.locator(".sun-sky-pressure-card .sun-sky-metric-label").bounding_box()["y"]
        assert abs(page.locator("#sun-sky-pressure").bounding_box()["y"] -
                   page.locator("#sun-sky-pressure-trend").bounding_box()["y"]) < 6
        for reading, detail in (("#sun-sky-dew", "#sun-sky-comfort"),
                                ("#sun-sky-pressure", "#sun-sky-pressure-trend")):
            value_box = page.locator(reading).bounding_box()
            detail_box = page.locator(detail).bounding_box()
            assert detail_box["x"] - value_box["x"] - value_box["width"] >= 7.5
        dew = page.locator(".sun-sky-dew-card").bounding_box()
        cloud = page.locator(".sun-sky-cloud-card").bounding_box()
        pressure = page.locator(".sun-sky-pressure-card").bounding_box()
        moon = page.locator("#sun-sky-moon-metric").bounding_box()
        assert dew["x"] == cloud["x"] and pressure["x"] == moon["x"]
        assert dew["width"] < pressure["width"]
        assert max(box["height"] for box in (dew, cloud, pressure, moon)) - min(box["height"] for box in (dew, cloud, pressure, moon)) <= 1
        page.evaluate("""() => { Date.now = () => 1700010000 * 1000;
            sunSky.render(window.fixture, 'imperial', false); }""")
        assert "Nighttime · Sunrise in" in page.locator("#sun-sky-countdown").inner_text()
        assert page.locator("#sun-sky-night").inner_text() == "10h 07m"
        assert page.locator("#sun-sky-sun").evaluate("e => e.hasAttribute('hidden')")
        assert page.locator("#sun-sky-fill").get_attribute("d") == ""
        page.evaluate("""() => { delete window.formatWallTime;
            Date.now = () => 1700000000 * 1000;
            sunSky.render(window.fixture, 'imperial', false, 1699900000); }""")
        assert page.locator("#sun-sky-countdown").inner_text().startswith("Cached ·")
        assert page.locator(".sun-sky-pressure-card").get_attribute("title").startswith("Cached ·")
        assert page.locator("#sun-sky-sunrise").inner_text() == "—"
        page.evaluate("""() => { Date.now = () => 1701000000 * 1000;
            sunSky.render(window.fixture, 'imperial', false, 1699900000); }""")
        assert page.locator("#sun-sky-countdown").inner_text() == "Cached · Daylight unavailable"
        assert page.locator("#sun-sky-duration").inner_text() == "—"
        assert page.locator("#sun-sky-night").inner_text() == "—"
        page.evaluate("sunSky.render({current:{}, days:[]}, 'metric', false)")
        assert page.locator("#sun-sky-countdown").inner_text() == "Daylight unavailable"
        assert page.locator("#sun-sky-phase").inner_text() == "—"
        assert cloud_fill.get_attribute("height") == "0"
        assert page.locator("#sun-sky-moon-lit").get_attribute("d") == ""
        assert "unavailable" in page.locator("#sun-sky-moon-metric").get_attribute("title")
        page.evaluate("""() => {
            Date.now = () => Date.parse('2026-11-28T04:00:00Z');
            sunSky.render({timezone: 'America/Los_Angeles', current: {cloud_cover: 100}, days: [
                {date: '2026-11-27', moon_phase: 0.65},
                {date: '2026-11-28', moon_phase: 0.75}
            ]}, 'imperial', false);
        }""")
        assert page.locator("#sun-sky-phase").inner_text() == "Waning gibbous"
        assert cloud_fill.get_attribute("height") == "14"
        for light in (False, True):
            page.evaluate("light => document.body.classList.toggle('light', light)", light)
            assert page.locator(".sun-sky").evaluate("e => e.scrollWidth <= e.clientWidth")
        browser.close()
