"""Content fitting for each resize handle in a headless browser."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_double_click_fits_content_and_persists():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    html = """<style>
      body {margin:0} .layout {--sidebar-width:340px} #city-sidebar {width:var(--sidebar-width);height:800px}
      #dashboard > section {margin-bottom:14px} .panel {box-sizing:border-box;padding:10px}
      .bottom {display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}
      .warning-tray.is-open {height:var(--warning-height, 100px);overflow:auto}
      #sidebar-resize {width:4px;height:100px}
      </style><div class='layout'><aside id='city-sidebar'><span style='display:block;width:300px'>City example</span>
      <section class='sidebar-warnings'><div id='warning-tray' class='warning-tray is-open'>
      <div style='height:180px'>warning</div></div></section></aside>
      <div id='sidebar-resize' role='separator'></div><main><div style='display:flex;overflow:auto;width:500px'>
      """ + "<span style='flex:none;width:100px'>hour</span>" * 24 + """</div></main></div>
      <div id='dashboard'><section class='panel hero'><div style='height:100px'>current</div></section>
      <section class='panel'><div style='height:110px'>hourly</div></section>
      <div class='bottom'><section class='panel'><div style='width:220px;height:120px'>daily</div></section>
      <section class='panel'><div style='width:260px;height:130px'>chart</div></section>
      <section class='panel'><div style='height:100px'>other</div></section></div></div>"""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1400, "height": 1600})
        page.route("https://resize.test/", lambda route: route.fulfill(body=html, content_type="text/html"))
        page.goto("https://resize.test/")
        page.add_style_tag(content=(root / "panel-resize.css").read_text(encoding="utf-8"))
        for script in ("sidebar-resize.js", "panel-resize.js"):
            page.add_script_tag(content=(root / script).read_text(encoding="utf-8"))
        page.get_by_role("separator", name="Resize current panel height").dispatch_event("dblclick")
        assert float(page.evaluate("localStorage.getItem('dweather-panel-resize:current')")) == 120
        initial_width = page.locator(".bottom > .panel").nth(0).bounding_box()["width"]
        page.get_by_role("separator", name="Resize daily forecast width").dispatch_event("dblclick")
        widths = page.locator(".bottom > .panel").evaluate_all("els => els.map(e => e.getBoundingClientRect().width)")
        assert widths[0] < initial_width
        for name, key in (("Resize current panel height", "current"), ("Resize hourly panel height", "hourly"),
                          ("Resize bottom panel height", "bottom"), ("Resize daily forecast width", "columns"),
                          ("Resize chart width", "columns"), ("Resize warnings and notices height", "warnings")):
            page.get_by_role("separator", name=name).dispatch_event("dblclick")
            assert page.evaluate("key => localStorage.getItem('dweather-panel-resize:' + key)", key) is not None
        assert float(page.evaluate("localStorage.getItem('dweather-panel-resize:current')")) == 120
        assert float(page.evaluate("localStorage.getItem('dweather-panel-resize:hourly')")) == 130
        assert float(page.evaluate("localStorage.getItem('dweather-panel-resize:bottom')")) == 150
        assert float(page.evaluate("localStorage.getItem('dweather-panel-resize:warnings')")) >= 180
        page.locator("#sidebar-resize").dispatch_event("dblclick")
        assert float(page.evaluate("localStorage.getItem('dweather-sidebar-width')")) == 300
        browser.close()


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_sidebar_fit_with_hourly_strip():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1600, "height": 900})
        page.route("https://resize.test/", lambda route: route.fulfill(
            body=(root / "index.html").read_text(encoding="utf-8"), content_type="text/html"))
        page.route("https://resize.test/static/**", lambda route: route.abort())
        page.goto("https://resize.test/")
        page.add_style_tag(content=(root / "style.css").read_text(encoding="utf-8"))
        page.evaluate("""() => {
          document.querySelector('#dashboard').hidden = false;
          const strip = document.querySelector('#hours');
          for (let i = 0; i < 24; i++) {
            const item = document.createElement('div'); item.style.cssText = 'flex:none;width:100px';
            item.textContent = i + ':00'; strip.append(item);
          }
          const city = document.createElement('div'); city.style.cssText = 'width:300px;flex:none';
          city.textContent = 'A city with a longer name'; document.querySelector('#city-sidebar').append(city);
        }""")
        page.add_script_tag(content=(root / "sidebar-resize.js").read_text(encoding="utf-8"))
        page.locator('#sidebar-resize').dispatch_event('dblclick')
        width = page.locator('#city-sidebar').bounding_box()['width']
        assert 300 <= width <= 360
        browser.close()
