"""Verify equal spacing between dashboard panels at responsive widths."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_panel_gaps_match_across_responsive_layouts():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    html = """<div class="layout"><aside id="city-sidebar">Cities</aside><div id="sidebar-resize" class="sidebar-resize"></div><main><div id="dashboard"><section class="panel">Current</section>
      <section class="panel">Hourly</section><div class="bottom">
      <section class="panel">Days</section><section class="panel">Chart</section>
      <section class="panel">Sun</section></div></div></main></div>"""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page()
        page.set_content(html)
        page.add_style_tag(content=(root / "style.css").read_text(encoding="utf-8"))
        for width in (1400, 800, 500):
            page.set_viewport_size({"width": width, "height": 1000})
            gaps = page.evaluate("""() => {
              const [hero, hourly] = document.querySelectorAll('#dashboard > .panel');
              const [first, second, third] = document.querySelectorAll('.bottom > .panel');
              const box = e => e.getBoundingClientRect();
              const reference = box(hourly).top - box(hero).bottom;
              const values = [box(first).top - box(hourly).bottom];
              if (box(first).top === box(second).top) values.push(box(second).left - box(first).right);
              else values.push(box(second).top - box(first).bottom);
              if (box(second).top === box(third).top) values.push(box(third).left - box(second).right);
              else values.push(box(third).top - box(second).bottom);
              return [reference, ...values];
            }""")
            assert all(abs(gap - 14) < 1 for gap in gaps), (width, gaps)
        page.set_viewport_size({"width": 1400, "height": 1000})
        gap, left, right = page.evaluate("""() => {
          const sidebar = document.querySelector('#city-sidebar').getBoundingClientRect();
          const panel = document.querySelector('#dashboard > .panel').getBoundingClientRect();
          const handle = document.querySelector('#sidebar-resize').getBoundingClientRect();
          return [panel.left - sidebar.right, handle.left - sidebar.right, panel.left - handle.right];
        }""")
        assert abs(gap - 14) < 1
        assert abs(left - right) < 1
        browser.close()
