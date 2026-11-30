"""Headless checks for hero alignment, controls and responsive widths."""
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_hero_alignment_and_responsive_layout():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    hero = re.search(r'<section class="panel hero">.*?</section>', html, re.DOTALL).group()
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        try:
            page = browser.new_page(viewport={"width": 1200, "height": 800})
            page.set_content(f'<div id="dashboard">{hero}</div>')
            page.add_style_tag(content=(root / "style.css").read_text(encoding="utf-8"))
            page.add_script_tag(content=(root / "hero-icons.js").read_text(encoding="utf-8"))
            page.evaluate("""() => {
                document.querySelector('#city-name').textContent = 'San Francisco, CA';
                document.querySelector('#temperature').textContent = '69°';
                document.querySelector('#hero-icon').append(dweatherHero.weatherIcon('partly-cloudy-day'));
                document.querySelector('#condition').textContent = 'Partially cloudy';
                document.querySelector('#high-low').innerHTML = '<span class="hero-high">↑ 55°</span><span class="hero-low">↓ 50°</span>';
                document.querySelector('#updated').textContent = 'Updated 3m ago';
                const metrics = document.querySelector('#metrics');
                for (const type of ['wind', 'sunrise', 'sunset', 'humidity', 'uv', 'feels', 'visibility'])
                    dweatherHero.metric(metrics, type, '12 mph', type);
            }""")
            metrics = page.locator(".metrics").bounding_box()
            utility = page.locator(".hero-updated").bounding_box()
            left = page.locator(".hero-main").bounding_box()
            assert left["x"] + left["width"] <= metrics["x"]
            assert metrics["x"] + metrics["width"] <= utility["x"]
            top_delta = page.evaluate("""() => {
                const top = selector => { const r = document.createRange();
                    r.selectNodeContents(document.querySelector(selector)); return r.getBoundingClientRect().top; };
                return top('#updated') - top('.metric-value');
            }""")
            assert abs(top_delta) <= 1, f"timestamp and metric text tops differ by {top_delta}px"
            for width in (1200, 1600, 2200):
                page.set_viewport_size({"width": width, "height": 800})
                assert page.locator(".metrics").bounding_box()["width"] <= 616
                for selector in ("#condition", ".hero-high", ".hero-low"):
                    assert page.locator(selector).evaluate("e => e.getClientRects().length === 1 && e.scrollWidth <= e.clientWidth")
                assert page.locator(".hero-high").bounding_box()["y"] == page.locator(".hero-low").bounding_box()["y"]
            page.set_viewport_size({"width": 1200, "height": 800})
            page.evaluate("""() => {
                document.querySelector('#city-name').textContent = 'LongUnbrokenCityNameForResponsiveLayoutTesting';
                document.querySelector('#condition').textContent = 'LongUnbrokenWeatherDescriptionForResponsiveTesting';
            }""")
            for width in (821, 900, 1024, 1200):
                page.set_viewport_size({"width": width, "height": 800})
                assert page.locator(".hero").evaluate("e => e.scrollWidth <= e.clientWidth")
                assert page.evaluate("""() => {
                    const left = document.querySelector('.hero-main').getBoundingClientRect();
                    const highLow = document.querySelector('#high-low').getBoundingClientRect();
                    const metrics = document.querySelector('.metrics').getBoundingClientRect();
                    return highLow.right <= left.right + 1 && left.right <= metrics.left;
                }""")
                assert page.evaluate("""() => {
                    const nodes = [...document.querySelectorAll('.metrics .metric')];
                    return nodes.every((node, index) => {
                        const box = node.getBoundingClientRect();
                        const next = nodes[index + 1]?.getBoundingClientRect();
                        const text = node.querySelector('.metric-value').getBoundingClientRect();
                        return text.right <= box.right + 1 && (!next || next.top > box.top || box.right <= next.left);
                    });
                }""")
            for width in (820, 460, 390):
                page.set_viewport_size({"width": width, "height": 800})
                for light in (False, True):
                    page.evaluate("light => { document.body.classList.toggle('light', light); document.querySelector('.hero').classList.toggle('weather-art', light); }", light)
                    assert page.locator(".hero").evaluate("e => e.scrollWidth <= e.clientWidth")
                    assert page.get_by_role("button", name="Refresh weather").is_visible()
        finally:
            browser.close()
