"""Headless checks for using extra forecast-panel height."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_forecast_and_sun_sky_spread_only_when_space_is_available():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    html = """<div class='bottom user-height' style='--bottom-height:400px'>
      <section class='panel'><h3>10-Day Forecast</h3><div id='days'>
        <div class='day'>Day 1</div><div class='day'>Day 2</div><div class='day'>Day 3</div>
        <div class='day'>Day 4</div><div class='day'>Day 5</div><div class='day'>Day 6</div>
      </div></section><section class='panel'>Chart</section>
      <section class='panel sun-sky'><div class='sun-sky-heading'>Sun &amp; Sky</div>
        <div class='sun-sky-solar'><div class='sun-sky-arc' style='height:80px'>Arc</div><div class='sun-sky-badge'>Daylight Night</div></div><div class='sun-sky-grid'><div class='sun-sky-metric sun-sky-dew-card'>First</div><div class='sun-sky-metric sun-sky-pressure-card'>Second</div><div class='sun-sky-metric sun-sky-cloud-card'>Third</div><div class='sun-sky-metric' id='sun-sky-moon-metric'>Fourth</div></div>
      </section></div>"""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.set_content(html)
        for name in ("style.css", "sun-sky.css", "panel-resize.css"):
            page.add_style_tag(content=(root / name).read_text(encoding="utf-8"))
        last_day = page.locator('#days .day').last
        metrics = page.locator('.sun-sky-grid > div').last
        arc = page.locator('.sun-sky-arc')
        before = (last_day.bounding_box()['y'], metrics.bounding_box()['y'], arc.bounding_box()['y'])
        page.locator('.bottom').evaluate("e => e.style.setProperty('--bottom-height', '650px')")
        after = (last_day.bounding_box()['y'], metrics.bounding_box()['y'], arc.bounding_box()['y'])
        assert after[0] - before[0] > 200
        assert after[1] - before[1] > 100
        heights = page.locator(".sun-sky-grid > div").evaluate_all("els => els.map(e => e.getBoundingClientRect().height)")
        assert max(heights) - min(heights) <= 1
        assert after[2] - before[2] > 40
        assert page.evaluate("""() => [...document.querySelectorAll('.bottom > .panel')]
            .every(e => e.scrollHeight <= e.clientHeight)""")
        page.locator('.bottom').evaluate("e => e.style.setProperty('--bottom-height', '100px')")
        assert page.locator('.bottom > .panel').first.evaluate('e => e.scrollHeight > e.clientHeight')
        assert page.locator('.sun-sky').evaluate('e => e.scrollHeight > e.clientHeight')
        browser.close()
