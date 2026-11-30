"""Verify the approved minimum typography against rendered, scaled SVG labels."""

import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_minimum_text_size_and_chart_scrolling():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        for width in (390, 1400):
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.set_content((root / "index.html").read_text(encoding="utf-8"))
            for name in ("style.css", "sun-sky.css", "typography.css"):
                page.add_style_tag(content=(root / name).read_text(encoding="utf-8"))
            page.evaluate("""() => {
                document.querySelector('#dashboard').hidden = false;
                window.$ = id => document.getElementById(id);
                window.display = (value, suffix = '') => value == null ? '—' : `${value}${suffix}`;
            }""")
            page.add_script_tag(content=(root / "weather-chart.js").read_text(encoding="utf-8"))
            page.evaluate("""() => renderChart(Array.from({length: 10}, (_, i) => ({
                date: `2026-11-${String(10 + i).padStart(2, '0')}`,
                high: 60 + i, low: 40 + i, precipitation_probability: 50
            })), 'imperial')""")
            sizes = page.evaluate("""() => {
                const svg = document.querySelector('#chart svg');
                return {
                    chart: Math.min(...[...svg.querySelectorAll('text')].map(
                        e => parseFloat(getComputedStyle(e).fontSize) * svg.getScreenCTM().a)),
                    pressure: parseFloat(getComputedStyle(document.querySelector('#sun-sky-pressure-trend')).fontSize),
                    metric: parseFloat(getComputedStyle(document.querySelector('.sun-sky-metric')).fontSize),
                    pageFits: document.documentElement.scrollWidth <= innerWidth,
                    chartScrolls: document.querySelector('#chart').scrollWidth >= 560,
                };
            }""")
            assert sizes["chart"] >= 13.99
            assert sizes["pressure"] >= 14 and sizes["metric"] >= 14
            assert sizes["pageFits"] and sizes["chartScrolls"]
            page.close()
        browser.close()
