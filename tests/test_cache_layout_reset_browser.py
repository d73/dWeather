"""Check that cache clearing resets only this browser's saved layout."""

import os
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright

from dweather.config import Config


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_cache_clear_resets_layout_only_after_success():
    root = Path(__file__).resolve().parents[1] / "dweather" / "web"
    chrome = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        pytest.skip("Chrome not installed")
    config = {**asdict(Config()), "api_key_set": False, "api_key_status": "missing", "config_notice": None}
    state = {"fail": False, "clears": 0}

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/":
            route.fulfill(body=(root / "index.html").read_text(encoding="utf-8"), content_type="text/html")
        elif path.startswith("/static/"):
            file = root / Path(path).name
            if file.is_file():
                content_type = "text/css" if file.suffix == ".css" else "text/javascript"
                route.fulfill(body=file.read_bytes(), content_type=content_type)
            else:
                route.fulfill(status=404)
        elif path == "/api/bootstrap":
            route.fulfill(json={"token": "test", "config": config, "readings": {}, "weather": None,
                                "dismissals": {"notices": [], "alerts": {}, "notice_expiries": {}}})
        elif path == "/api/config":
            route.fulfill(json=config)
        elif path == "/api/background-status":
            route.fulfill(json={"error": None})
        elif path == "/api/cache/clear":
            state["clears"] += 1
            if state["fail"]:
                route.fulfill(status=500, json={"detail": "Clear failed"})
            else:
                route.fulfill(json={"ok": True})
        else:
            route.fulfill(status=404, json={"detail": "Not found"})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.route("https://dweather.test/**", serve)
        page.goto("https://dweather.test/", wait_until="networkidle")
        entries = {"dweather-sidebar-width": "450", "dweather-panel-resize:hourly": "240",
                   "dweather-panel-resize:bottom": "300",
                   "dweather-panel-resize:forecast-offset": "20", "dweather-panel-resize:columns": "[1,2,1]",
                   "dweather-panel-resize:warnings": "150", "unrelated-setting": "keep"}
        page.evaluate("entries => Object.entries(entries).forEach(([k,v]) => localStorage.setItem(k,v))", entries)
        page.reload(wait_until="networkidle")
        sidebar_width = "e => getComputedStyle(e).getPropertyValue('--sidebar-width').trim()"
        assert page.locator(".layout").evaluate(sidebar_width) == "450px"
        page.locator("#settings-open").click()
        page.get_by_role("tab", name="Locations & API").click()
        page.locator("#clear-cache").click()
        dialog = page.get_by_role("dialog").filter(has_text="Clear cached weather?")
        assert "divider positions will reset" in dialog.inner_text()
        dialog.get_by_role("button", name="Cancel").click()
        assert state["clears"] == 0
        assert page.evaluate("localStorage.getItem('dweather-sidebar-width')") == "450"
        state["fail"] = True
        page.locator("#clear-cache").click()
        dialog.get_by_role("button", name="Clear cache").click()
        page.wait_for_function("() => document.querySelector('#notice').textContent.includes('Clear failed')")
        assert page.evaluate("localStorage.getItem('dweather-sidebar-width')") == "450"
        state["fail"] = False
        page.locator("#clear-cache").click()
        with page.expect_navigation(wait_until="domcontentloaded"):
            dialog.get_by_role("button", name="Clear cache").click()
        assert page.evaluate("""() => Object.keys(localStorage).filter(k => k === 'dweather-sidebar-width'
            || k.startsWith('dweather-panel-resize:'))""") == []
        assert page.evaluate("localStorage.getItem('unrelated-setting')") == "keep"
        assert page.locator(".layout").evaluate(sidebar_width) == "340px"
        assert state["clears"] == 2
        browser.close()
