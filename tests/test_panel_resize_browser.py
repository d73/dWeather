"""Behavior checks for pointer, keyboard and persisted panel sizes."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_panel_resize_and_persistence():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    html = """<style>body {margin:0} #city-sidebar {height:800px;width:250px;position:absolute;left:0;top:0}
    .panel {height:180px} #dashboard > section {margin-bottom:14px}
    .bottom {display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px}
    .warning-tray.is-open {height:200px;overflow:auto}</style>
    <aside id='city-sidebar'><section class='sidebar-warnings'><div id='warning-tray' class='warning-tray is-open'></div></section></aside>
    <div id='dashboard'><section class='panel hero'></section><section class='panel'></section>
    <div class='bottom'><section class='panel'></section><section class='panel'></section><section class='panel'></section></div></div>"""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.route("https://resize.test/", lambda route: route.fulfill(body=html, content_type="text/html"))
        page.goto("https://resize.test/")
        page.add_style_tag(content=(root / "panel-resize.css").read_text(encoding="utf-8"))
        script = (root / "panel-resize.js").read_text(encoding="utf-8")
        page.add_script_tag(content=script)
        handles = page.locator('[role="separator"]')
        assert handles.count() >= 1
        assert all(title == "Drag to resize" for title in handles.evaluate_all("nodes => nodes.map(n => n.title)"))
        edge = page.get_by_role("separator", name="Resize current panel height")
        assert edge.bounding_box()["y"] >= page.locator(".hero").bounding_box()["y"] + page.locator(".hero").bounding_box()["height"]
        hero_height = page.locator(".hero").bounding_box()["height"]
        edge.focus(); page.keyboard.press("ArrowDown")
        assert page.locator(".hero").bounding_box()["height"] == hero_height + 10
        edge.focus()
        for _ in range(60):
            page.keyboard.press("ArrowDown")
        assert page.evaluate("document.documentElement.scrollHeight <= document.documentElement.clientHeight")
        divider = page.get_by_role("separator", name="Resize daily forecast width")
        first = page.locator(".bottom > .panel").nth(0).bounding_box()
        second = page.locator(".bottom > .panel").nth(1).bounding_box()
        divider_box = divider.bounding_box()
        assert divider_box["x"] >= first["x"] + first["width"] - 0.5
        assert divider_box["x"] + divider_box["width"] <= second["x"] + 0.5
        before = page.locator(".bottom > .panel").nth(0).bounding_box()["width"]
        divider.focus(); page.keyboard.press("ArrowRight")
        assert page.locator(".bottom > .panel").nth(0).bounding_box()["width"] > before
        grip = page.get_by_role("separator", name="Resize warnings and notices height")
        assert grip.is_visible()
        grip.focus(); page.keyboard.press("ArrowUp")
        assert page.evaluate("localStorage.getItem('dweather-panel-resize:warnings')") is not None
        saved = page.evaluate("localStorage.getItem('dweather-panel-resize:current')")
        page.reload()
        page.add_style_tag(content=(root / "panel-resize.css").read_text(encoding="utf-8"))
        page.add_script_tag(content=script)
        assert page.locator(".hero").bounding_box()["height"] == float(saved)
        browser.close()

@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_real_dashboard_can_shrink_and_regrow_without_page_scroll():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.route("https://resize.test/", lambda route: route.fulfill(body=(root / "index.html").read_text(encoding="utf-8"), content_type="text/html"))
        page.route("https://resize.test/static/**", lambda route: route.abort())
        page.goto("https://resize.test/")
        for name in ("style.css", "sun-sky.css", "typography.css", "panel-resize.css"):
            page.add_style_tag(content=(root / name).read_text(encoding="utf-8"))
        page.evaluate("document.querySelector('#dashboard').hidden=false; document.querySelector('footer').hidden=false")
        page.add_script_tag(content=(root / "sidebar-resize.js").read_text(encoding="utf-8"))
        page.add_script_tag(content=(root / "panel-resize.js").read_text(encoding="utf-8"))
        sidebar = page.locator("#city-sidebar")
        sidebar_edge = page.locator("#sidebar-resize")
        box = sidebar_edge.bounding_box()
        assert page.evaluate("""([x, y]) => document.elementFromPoint(x, y).id""",
                             [box["x"] + box["width"] / 2, box["y"] + 100]) == "sidebar-resize"
        initial_width = sidebar.bounding_box()["width"]
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 100)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] / 2 + 30, box["y"] + 100, steps=3)
        page.mouse.up()
        assert abs(sidebar.bounding_box()["width"] - initial_width - 30) < 1
        handle = page.get_by_role("separator", name="Resize bottom panel height")
        panel = page.locator(".bottom")
        initial = panel.bounding_box()["height"]
        handle.focus()
        for _ in range(5):
            page.keyboard.press("ArrowUp")
        assert panel.bounding_box()["height"] < initial
        for _ in range(5):
            page.keyboard.press("ArrowDown")
        assert abs(panel.bounding_box()["height"] - initial) < 2
        for _ in range(100):
            page.keyboard.press("ArrowDown")
        assert page.evaluate("document.documentElement.scrollHeight <= document.documentElement.clientHeight")
        browser.close()

