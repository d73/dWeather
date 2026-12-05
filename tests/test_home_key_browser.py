"""Headless checks for home-city startup and local key reveal."""

import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import urlopen

import pytest
from browser_helpers import browser_server_command, chrome_path
from playwright.sync_api import sync_playwright

from dweather.cache import Cache
from dweather.config import Config, save_config
from dweather.models import City


@pytest.mark.integration
@unittest.skipUnless(os.name == "nt", "Windows headless browser integration")
class HomeAndKeyBrowserTests(unittest.TestCase):
    def test_home_order_refresh_and_key_reveal(self):
        chrome = chrome_path()
        if chrome is None:
            self.skipTest("Google Chrome is unavailable")
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            a, b, c = City("Seattle", 10, 20), City("Boston", 30, 40), City("Miami", 50, 60)
            save_config(root / "config.json", Config(cities=[a, b, c], home_city=a.id, selected_city=b.id))
            cache = Cache(root / "cache")
            for city, temperature in ((a, 40), (b, 50), (c, 60)):
                cache.put(
                    f"timeline:imperial:{city.id}",
                    {
                        "latitude": city.latitude,
                        "longitude": city.longitude,
                        "currentConditions": {"temp": temperature, "conditions": "Clear"},
                        "days": [{"datetime": "2026-11-20", "tempmax": 70, "tempmin": 50}],
                    },
                )
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            test_key = "test-key-for-ui-reveal"
            (root / "secrets").mkdir()
            (root / "secrets" / ".env").write_text(f"VISUAL_CROSSING_API_KEY={test_key}\n", encoding="utf-8")
            env = {
                **os.environ,
                "DWEATHER_DATA_DIR": str(root),
                "DWEATHER_PORT": str(port),
            }
            env.pop("VISUAL_CROSSING_API_KEY", None)
            process = subprocess.Popen(
                browser_server_command(),
                cwd=project,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            base = f"http://127.0.0.1:{port}"
            try:
                deadline = time.monotonic() + 15
                while True:
                    try:
                        with urlopen(base + "/api/health", timeout=1):
                            break
                    except OSError:
                        if process.poll() is not None or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
                    try:
                        page = browser.new_page(viewport={"width": 1366, "height": 768})
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.route("**/api/key/verify", lambda route: route.fulfill(json={"status": "valid"}))
                        page.goto(base, wait_until="networkidle")
                        page.wait_for_function("document.querySelector('#city-name').textContent === 'Seattle'")
                        self.assertEqual(page.locator(".city-row.active").get_attribute("data-city-id"), a.id)
                        page.get_by_role("button", name="Settings", exact=True).click()
                        close_settings = page.get_by_role("button", name="Close settings")
                        tooltip = page.locator(".instant-tip")
                        self.assertTrue(tooltip.is_hidden())
                        close_settings.focus()
                        self.assertTrue(tooltip.is_hidden())
                        close_settings.hover()
                        self.assertTrue(tooltip.is_visible())
                        self.assertEqual(tooltip.inner_text(), "Close settings")
                        page.get_by_role("heading", name="Settings", exact=True).hover()
                        self.assertTrue(tooltip.is_hidden())
                        locations_tab = page.get_by_role("tab", name="Locations & API")
                        locations_tab.click()
                        self.assertEqual(locations_tab.get_attribute("aria-selected"), "true")
                        hovered_outline = locations_tab.evaluate("tab => getComputedStyle(tab).outline")
                        page.get_by_role("heading", name="Settings", exact=True).hover()
                        self.assertEqual(locations_tab.evaluate("tab => getComputedStyle(tab).outline"), hovered_outline)
                        self.assertEqual(locations_tab.evaluate("tab => getComputedStyle(tab).outlineStyle"), "solid")
                        page.locator("#home-city").select_option(c.id)
                        page.wait_for_function(
                            "id => document.querySelector('.city-row').dataset.cityId === id", arg=c.id
                        )
                        self.assertEqual(page.locator(".city-row.active").get_attribute("data-city-id"), a.id)
                        self.assertEqual(
                            page.locator(".city-row").evaluate_all("els => els.map(e => e.dataset.cityId)"),
                            [c.id, a.id, b.id],
                        )
                        page.locator("#settings-close").click()
                        page.locator(f'.city-row[data-city-id="{b.id}"] .city').click()
                        page.wait_for_function(
                            "id => document.querySelector('.city-row.active').dataset.cityId === id", arg=b.id
                        )
                        page.reload(wait_until="networkidle")
                        page.wait_for_function(
                            "id => document.querySelector('.city-row.active').dataset.cityId === id", arg=c.id
                        )
                        self.assertEqual(page.locator("#city-name").inner_text(), "Miami")
                        self.assertIn("60", page.locator("#temperature").inner_text())
                        page.get_by_role("button", name="Settings", exact=True).click()
                        page.get_by_role("tab", name="Locations & API").click()
                        field = page.locator("#settings-key")
                        page.wait_for_function("document.querySelector('#settings-key').placeholder === '••••••••'")
                        self.assertEqual(field.get_attribute("placeholder"), "••••••••")
                        self.assertEqual(field.evaluate("e => e.labels[0].textContent"), "Visual Crossing API key")
                        page.locator('label[for="settings-key"]').hover()
                        self.assertTrue(tooltip.is_visible())
                        self.assertEqual(
                            tooltip.inner_text(),
                            "Stored in config/secrets/.env, or secrets/.env under DWEATHER_DATA_DIR",
                        )
                        for light in (False, True):
                            contrast = field.evaluate("""(e, light) => {
                                const hadLight = document.body.classList.contains('light');
                                document.body.classList.toggle('light', light);
                                const rgb = s => s.match(/[\\d.]+/g).slice(0, 3).map(Number);
                                const luminance = c => c.map(v => v / 255).map(v =>
                                    v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
                                ).reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
                                const ink = luminance(rgb(getComputedStyle(e, '::placeholder').color));
                                const bg = luminance(rgb(getComputedStyle(e).backgroundColor));
                                document.body.classList.toggle('light', hadLight);
                                return (Math.max(ink, bg) + 0.05) / (Math.min(ink, bg) + 0.05);
                            }""", light)
                            self.assertGreaterEqual(contrast, 4.5)
                        self.assertEqual(field.input_value(), "")
                        page.get_by_role("button", name="Show API key").click()
                        page.wait_for_function(
                            "key => document.querySelector('#settings-key').value === key", arg=test_key
                        )
                        self.assertEqual(field.input_value(), test_key)
                        self.assertEqual(field.get_attribute("type"), "text")
                        page.get_by_role("button", name="Hide API key").click()
                        self.assertEqual(field.input_value(), "")
                        self.assertEqual(field.get_attribute("type"), "password")
                        page.get_by_role("button", name="Show API key").click()
                        page.wait_for_function(
                            "key => document.querySelector('#settings-key').value === key", arg=test_key
                        )
                        self.assertEqual(field.input_value(), test_key)
                        page.locator("#settings-close").click()
                        self.assertEqual(field.input_value(), "")
                        self.assertEqual(field.get_attribute("type"), "password")
                        page.get_by_role("button", name="Settings", exact=True).click()
                        page.get_by_role("tab", name="Locations & API").click()
                        field.fill("new-draft")
                        self.assertEqual(field.input_value(), "new-draft")
                        page.get_by_role("button", name="Show API key").click()
                        self.assertEqual(field.input_value(), "new-draft")
                        self.assertEqual(field.get_attribute("type"), "text")
                        page.locator("#settings-close").click()
                        page.get_by_role("button", name="Settings", exact=True).click()
                        page.get_by_role("tab", name="Locations & API").click()
                        page.evaluate("""() => {
                            const original = window.fetch;
                            window.fetch = (url, options) => String(url).endsWith('/api/key/reveal')
                                ? new Promise(resolve => { window.resolveReveal = resolve; }) : original(url, options);
                        }""")
                        page.get_by_role("button", name="Show API key").click()
                        page.wait_for_function('typeof window.resolveReveal === "function"')
                        page.locator("#settings-close").click()
                        page.evaluate("""window.resolveReveal(new Response(
                            JSON.stringify({key:'stale-test-key'}), {headers: {'Content-Type':'application/json'}}))""")
                        page.wait_for_timeout(100)
                        page.get_by_role("button", name="Settings", exact=True).click()
                        self.assertEqual(field.input_value(), "")
                        self.assertEqual(field.get_attribute("type"), "password")
                        page.locator("#settings-close").click()
                        b_button = page.locator(f'.city-row[data-city-id="{b.id}"] .city')
                        page.evaluate("""() => {
                            const refresh = refreshCityReadings;
                            refreshCityReadings = () => window.pendingCityReadings = refresh();
                        }""")

                        def is_reorder(response):
                            return response.url.endswith("/api/cities/reorder")

                        with page.expect_response(is_reorder) as first_move:
                            b_button.press("ArrowUp")
                        self.assertEqual(first_move.value.status, 200)
                        self.assertEqual(first_move.value.request.post_data_json, {"ids": [c.id, b.id, a.id]})
                        page.wait_for_function("() => !cityMoveInProgress")
                        # The readings refresh can replace every city button after the reorder finishes.
                        page.evaluate("() => window.pendingCityReadings")
                        self.assertEqual(page.evaluate("config.cities.map(city => city.id)"), [c.id, b.id, a.id])
                        self.assertEqual(page.evaluate("config.home_city"), c.id)
                        with page.expect_response(is_reorder) as second_move:
                            b_button.press("ArrowUp")
                        self.assertEqual(second_move.value.status, 200)
                        self.assertEqual(second_move.value.request.post_data_json, {"ids": [b.id, c.id, a.id]})
                        prompt = page.get_by_role("dialog", name="Set Boston as home?")
                        prompt.wait_for(state="visible")
                        self.assertTrue(
                            prompt.get_by_role("button", name="Set as home").evaluate(
                                "el => document.activeElement === el"
                            )
                        )
                        page.keyboard.press("Escape")
                        page.wait_for_function("() => !cityMoveInProgress")
                        self.assertEqual(page.locator(".city-row").first.get_attribute("data-city-id"), b.id)
                        self.assertEqual(page.evaluate("config.home_city"), c.id)
                        self.assertEqual(page.locator(".city-row.active").get_attribute("data-city-id"), c.id)
                        page.reload(wait_until="networkidle")
                        page.wait_for_function(
                            "id => document.querySelector('.city-row.active').dataset.cityId === id", arg=c.id
                        )
                        source = page.locator(f'.city-row[data-city-id="{a.id}"]')
                        target = page.locator(f'.city-row[data-city-id="{b.id}"]')
                        source_box, target_box = source.bounding_box(), target.bounding_box()
                        page.mouse.move(source_box["x"] + 10, source_box["y"] + 10)
                        page.mouse.down()
                        page.mouse.move(target_box["x"] + 10, target_box["y"] + 2, steps=10)
                        self.assertTrue(target.evaluate("el => el.classList.contains('city-drop-before')"))
                        self.assertTrue(source.evaluate("el => el.classList.contains('city-dragging')"))
                        page.evaluate("renderCities()")  # A weather reading can finish during a drag.
                        self.assertTrue(source.evaluate("el => el.classList.contains('city-dragging')"))
                        page.mouse.up()
                        prompt = page.get_by_role("dialog", name="Set Seattle as home?")
                        prompt.wait_for(state="visible")
                        page.keyboard.press("Enter")
                        page.wait_for_function("id => !cityMoveInProgress && config.home_city === id", arg=a.id)
                        self.assertEqual(page.locator(".city-row").first.get_attribute("data-city-id"), a.id)
                        self.assertEqual(page.locator(".city-row.active").get_attribute("data-city-id"), c.id)
                        page.reload(wait_until="networkidle")
                        page.wait_for_function(
                            "id => document.querySelector('.city-row.active').dataset.cityId === id", arg=a.id
                        )
                        self.assertFalse(errors, errors)
                    finally:
                        browser.close()
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
