"""Opt-in, headless browser checks against a disposable local service."""

import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

import pytest
from browser_helpers import browser_server_command, chrome_path
from browser_server import TOAST_LOG
from playwright.sync_api import sync_playwright

from dweather.cache import Cache
from dweather.config import Config, save_config
from dweather.models import City


@pytest.mark.integration
@unittest.skipUnless(os.name == "nt", "Windows headless browser integration")
class BrowserTests(unittest.TestCase):
    def test_dismissals_confirmation_and_settings(self):
        chrome = chrome_path()
        if chrome is None:
            self.skipTest("Google Chrome is unavailable")
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            city = City("Example City", 10, 20)
            save_config(root / "config.json", Config(cities=[city], home_city=city.id))
            Cache(root / "cache").put(
                f"timeline:imperial:{city.id}",
                {
                    "latitude": 10,
                    "longitude": 20,
                    "currentConditions": {"temp": 65, "conditions": "Clear"},
                    "days": [
                        {"datetime": "2026-11-20", "tempmax": 70, "tempmin": 55},
                        {"datetime": "2026-11-21", "tempmax": 68, "tempmin": 50},
                    ],
                    "alerts": [{"event": "Wind Advisory", "onset": "2026-11-20T08:00:00"}],
                },
            )
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = {
                **os.environ,
                "DWEATHER_DATA_DIR": str(root),
                "DWEATHER_PORT": str(port),
                "VISUAL_CROSSING_API_KEY": "",
            }
            process = subprocess.Popen(
                browser_server_command(),
                cwd=project,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            url = f"http://127.0.0.1:{port}"
            try:
                deadline = time.monotonic() + 15
                while True:
                    try:
                        with urlopen(url + "/api/health", timeout=1):
                            break
                    except OSError:
                        if process.poll() is not None or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
                    try:
                        page = browser.new_page(viewport={"width": 1366, "height": 768})
                        page.goto(url, wait_until="networkidle")
                        page.wait_for_function("""() => [...document.querySelectorAll('[role=separator]')].every(
                            e => e.dataset.tooltip === 'Drag to resize' && e.getAttribute('aria-label')?.startsWith('Resize '))""")
                        self.assertGreaterEqual(page.locator('[role="separator"]').count(), 7)
                        handle = page.get_by_role("separator", name="Resize current panel height")
                        handle.scroll_into_view_if_needed()
                        box = handle.bounding_box()
                        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                        page.mouse.move(x, y)
                        page.wait_for_function("() => !document.querySelector('.instant-tip').hidden && document.querySelector('.instant-tip').textContent === 'Drag to resize'")
                        tip_before = page.locator(".instant-tip").bounding_box()
                        page.mouse.move(x + 30, y)
                        tip_after = page.locator(".instant-tip").bounding_box()
                        self.assertAlmostEqual(tip_after["x"] - tip_before["x"], 30, delta=1)
                        page.evaluate("""() => document.querySelector('[aria-label="Resize current panel height"]')
                            .dispatchEvent(new PointerEvent('pointermove', {bubbles:true, clientX:innerWidth-1, clientY:innerHeight-1}))""")
                        self.assertTrue(page.locator(".instant-tip").evaluate("""e => {
                            const r = e.getBoundingClientRect();
                            return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
                        }"""))
                        page.mouse.down()
                        page.mouse.move(x + 35, y)
                        self.assertTrue(page.locator(".instant-tip").is_hidden())
                        page.mouse.up()
                        page.mouse.move(0, 0)
                        page.mouse.move(x + 30, y)
                        page.wait_for_function("() => !document.querySelector('.instant-tip').hidden")
                        handle.focus()
                        self.assertEqual(page.locator(".instant-tip").inner_text(), "Drag to resize")
                        page.wait_for_selector("#alerts .advisory")
                        sidebar_handle = page.locator("#sidebar-resize")
                        sidebar_handle.focus(); page.keyboard.press("ArrowRight")
                        sidebar_width = page.locator("#city-sidebar").bounding_box()["width"]
                        warning_handle = page.get_by_role("separator", name="Resize warnings and notices height")
                        warning_handle.focus(); page.keyboard.press("ArrowUp")
                        saved_warning_height = page.evaluate("localStorage.getItem('dweather-panel-resize:warnings')")
                        page.get_by_role("button", name="Collapse warnings").click()
                        page.reload(wait_until="networkidle")
                        page.wait_for_selector("#alerts .advisory", state="attached")
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        self.assertEqual(page.locator("#city-sidebar").bounding_box()["width"], sidebar_width)
                        self.assertEqual(page.evaluate("localStorage.getItem('dweather-panel-resize:warnings')"), saved_warning_height)
                        page.route("**/api/bootstrap", lambda route: route.fulfill(status=500, json={"detail": "Startup failed"}))
                        page.reload(wait_until="networkidle")
                        page.wait_for_function("document.querySelector('#notice').childElementCount > 0")
                        self.assertFalse(page.locator("#warning-tray").evaluate("e => e.inert"))
                        self.assertEqual(page.evaluate("localStorage.getItem('dweather-panel-resize:warning-open')"), "false")
                        page.unroute("**/api/bootstrap")
                        page.reload(wait_until="networkidle")
                        page.wait_for_selector("#alerts .advisory", state="attached")
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        page.evaluate("""() => { window.originalAlerts = [...currentAlerts];
                            renderAlerts([...currentAlerts, {event:'New test warning'}], selected); }""")
                        self.assertFalse(page.locator("#warning-tray").evaluate("e => e.inert"))
                        page.evaluate("renderAlerts(window.originalAlerts, selected)")
                        page.get_by_role("button", name="Collapse warnings").click()
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.reload(wait_until="networkidle")
                        page.wait_for_selector("#alerts .advisory")
                        self.assertFalse(page.locator("#warning-tray").evaluate("e => e.inert"))
                        page.evaluate("""() => { localStorage.removeItem('dweather-panel-resize:warnings');
                            document.querySelector('#warning-tray').style.removeProperty('--warning-height'); }""")
                        page.locator('#hours').evaluate("""strip => {
                            const card = document.createElement('div'); card.className = 'hour';
                            card.innerHTML = '<span>1 PM</span><span>☀</span><span>54°</span><span>💧 4%</span>';
                            strip.append(card);
                        }""")
                        self.assertTrue(page.locator('#hours .hour').first.evaluate("""card => {
                            const rect = card.getBoundingClientRect();
                            const strip = card.parentElement.getBoundingClientRect();
                            return rect.bottom <= strip.bottom - 1 && rect.top >= strip.top + 1 &&
                                card.parentElement.scrollHeight <= card.parentElement.clientHeight;
                        }"""))
                        for zoom in ('0.9', '1.25'):
                            page.locator('#hours').evaluate('(e, zoom) => { e.style.zoom = zoom; }', zoom)
                            self.assertTrue(page.locator('#hours').evaluate('e => e.scrollHeight <= e.clientHeight'))
                        page.locator('#hours').evaluate("e => { e.style.zoom = ''; }")
                        page.locator('#hours .hour').first.evaluate('e => e.remove()')
                        page.route("**/api/background-status", lambda route: route.fulfill(
                            json={"error": "Background weather is stale.", "code": "E_BACKGROUND_STALE"}
                        ))
                        page.evaluate("checkBackground()")
                        page.wait_for_selector("#worker-warning:not([hidden])")
                        self.assertTrue(page.locator("#worker-warning").evaluate("""e => {
                            const text = e.querySelector('span').getBoundingClientRect();
                            const close = e.querySelector('button').getBoundingClientRect();
                            return Math.abs(text.top - close.top) < 2 && close.left >= text.right;
                        }"""))
                        warning_count = page.locator('.alert-restore').inner_text()
                        page.get_by_role('button', name='Dismiss background warning').click()
                        page.wait_for_function("() => document.querySelector('#worker-warning').hidden")
                        self.assertEqual(page.locator('.alert-restore').inner_text(), warning_count)
                        self.assertEqual(page.locator('.notice-restore').get_attribute('aria-expanded'), 'true')
                        page.get_by_role('button', name='Show dismissed notices').click()  # collapse
                        self.assertEqual(page.locator('.notice-restore').get_attribute('aria-expanded'), 'false')
                        page.get_by_role('button', name='Show dismissed notices').click()  # restore
                        page.wait_for_selector("#worker-warning:not([hidden])")
                        page.get_by_role('button', name='Dismiss background warning').click()
                        page.wait_for_function("() => document.querySelector('#worker-warning').hidden")
                        self.assertTrue(page.get_by_role('button', name='Show dismissed notices').is_visible())
                        self.assertEqual(page.locator('.alert-restore').inner_text(), warning_count)
                        page.get_by_role('button', name='Show dismissed notices').click()  # collapse
                        page.get_by_role('button', name='Show dismissed notices').click()  # restore
                        page.wait_for_selector("#worker-warning:not([hidden])")
                        page.unroute("**/api/background-status")
                        page.evaluate("async () => await checkBackground()")
                        geometry = page.locator("#sidebar-resize").evaluate("""handle => {
                            const bar = handle.getBoundingClientRect();
                            const side = document.querySelector('#city-sidebar').getBoundingClientRect();
                            const pane = document.querySelector('#dashboard').getBoundingClientRect();
                            return [bar.left, bar.right, side.right, pane.left];
                        }""")
                        self.assertAlmostEqual((geometry[0] + geometry[1]) / 2, (geometry[2] + geometry[3]) / 2, delta=1)
                        self.assertTrue(page.evaluate("""() => {
                            const width = document.querySelector('#sidebar-resize').getBoundingClientRect().width;
                            const vertical = [...document.querySelectorAll('.panel-resize-vertical')];
                            const horizontal = [...document.querySelectorAll('.panel-resize-horizontal, .warning-resize')];
                            return width === 4 && vertical.every(e => e.getBoundingClientRect().width === width) &&
                                horizontal.every(e => e.getBoundingClientRect().height === width);
                        }"""))
                        page.wait_for_timeout(250)
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.classList.contains('is-open')"))
                        self.assertFalse(page.locator("#warning-tray").evaluate("e => e.inert"))
                        self.assertEqual(page.locator("#warning-tray").get_attribute("aria-hidden"), "false")
                        dashboard_top = page.locator("#dashboard").bounding_box()["y"]
                        toggle = page.get_by_role("button", name="Show weather warnings")
                        toggle_box = page.locator('#warning-controls button:visible').last.bounding_box()
                        settings_box = page.locator('#settings-open').bounding_box()
                        self.assertLessEqual(abs((toggle_box['x'] + toggle_box['width']) -
                                                 (settings_box['x'] + settings_box['width'])), 1)
                        tray_box = page.locator('#warning-tray').bounding_box()
                        self.assertGreaterEqual(toggle_box['y'] - (tray_box['y'] + tray_box['height']), 12)
                        self.assertGreaterEqual(tray_box['y'] -
                                                (page.locator('#cities').bounding_box()['y'] +
                                                 page.locator('#cities').bounding_box()['height']), 16)
                        page.set_viewport_size({"width": 1366, "height": 1000})
                        page.locator('#warning-tray').evaluate("""e => {
                            const extra = document.createElement('div');
                            extra.id = 'test-autosize-content';
                            extra.style.height = '300px';
                            e.append(extra);
                        }""")
                        page.wait_for_timeout(300)
                        dims = page.locator('#warning-tray').evaluate(
                            'e => ({client: e.clientHeight, scroll: e.scrollHeight, box: e.getBoundingClientRect().height})'
                        )
                        self.assertTrue(dims['client'] > 320 and dims['scroll'] <= dims['client'], dims)
                        self.assertGreaterEqual(page.locator('#warning-tray').bounding_box()['y'] -
                                                (page.locator('#cities').bounding_box()['y'] +
                                                 page.locator('#cities').bounding_box()['height']), 16)
                        page.locator('#test-autosize-content').evaluate('e => e.remove()')
                        page.set_viewport_size({"width": 1366, "height": 768})
                        page.wait_for_timeout(300)
                        self.assertEqual(page.locator('.advisory').evaluate('e => getComputedStyle(e).fontSize'), '14px')
                        self.assertTrue(page.evaluate("""() => {
                            const text = document.querySelector('.advisory > span').getBoundingClientRect();
                            const close = document.querySelector('.advisory > button').getBoundingClientRect();
                            return close.width <= 22 && Math.abs(close.top - text.top) <= 2;
                        }"""))
                        toggle.hover()
                        page.wait_for_function("() => !document.querySelector('.instant-tip').hidden")
                        toggle.click()
                        self.assertTrue(page.locator('.instant-tip').is_hidden())
                        page.mouse.move(0, 0)
                        toggle.hover()
                        page.wait_for_function("() => !document.querySelector('.instant-tip').hidden")
                        toggle.click()
                        self.assertTrue(page.locator('.instant-tip').is_hidden())
                        page.get_by_role("button", name="Collapse warnings").click()
                        page.wait_for_timeout(250)
                        self.assertEqual(page.locator("#dashboard").bounding_box()["y"], dashboard_top)
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.wait_for_timeout(250)
                        self.assertEqual(page.locator("#dashboard").bounding_box()["y"], dashboard_top)
                        page.keyboard.press("Escape")
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        self.assertTrue(page.get_by_role("button", name="Show weather warnings").evaluate("e => document.activeElement === e"))
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.set_viewport_size({"width": 390, "height": 844})
                        page.wait_for_timeout(250)
                        self.assertTrue(page.locator(".day .range").first.evaluate("""range => {
                            const [low, track, high] = [...range.children].map(el => el.getBoundingClientRect());
                            const bar = range.querySelector('.range-bar').getBoundingClientRect();
                            const row = range.closest('.day').getBoundingClientRect();
                            return bar.width > 0 && low.left >= row.left && high.right <= row.right &&
                                track.left - low.right >= 7.5 && high.left - track.right >= 7.5;
                        }"""))
                        mobile_top = page.evaluate("() => document.querySelector('#dashboard').getBoundingClientRect().top + scrollY")
                        page.get_by_role("button", name="Collapse warnings").click()
                        page.wait_for_timeout(250)
                        self.assertEqual(page.evaluate("() => document.querySelector('#dashboard').getBoundingClientRect().top + scrollY"), mobile_top)
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.wait_for_timeout(250)
                        self.assertEqual(page.evaluate("() => document.querySelector('#dashboard').getBoundingClientRect().top + scrollY"), mobile_top)
                        self.assertTrue(page.evaluate("""() => {
                            const side = document.querySelector('#city-sidebar').getBoundingClientRect();
                            const dashboard = document.querySelector('#dashboard').getBoundingClientRect();
                            return side.bottom <= dashboard.top;
                        }"""))
                        page.get_by_role("button", name="Collapse warnings").click()
                        page.evaluate("""() => {
                            window.drawerTestAlerts = Array.from({length: 20}, (_, i) => ({event: `Test warning ${i}`}));
                            renderAlerts(window.drawerTestAlerts, selected);
                        }""")
                        page.wait_for_timeout(250)
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => !e.inert && e.scrollHeight > e.clientHeight"))
                        self.assertGreaterEqual(page.locator('#cities').bounding_box()['height'],
                                                min(120, 0.15 * 844) - 1)
                        self.assertEqual(page.evaluate("() => document.querySelector('#dashboard').getBoundingClientRect().top + scrollY"), mobile_top)
                        page.evaluate("""() => {
                            dismissedAlerts.set(selected, new Set([alertKey(window.drawerTestAlerts[0])]));
                            renderAlerts(window.drawerTestAlerts, selected);
                        }""")
                        page.get_by_role("button", name="Show weather warnings").click()
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        self.assertTrue(page.evaluate("dismissedAlerts.get(selected).has(alertKey(window.drawerTestAlerts[0]))"))
                        page.evaluate("""() => {
                            dismissedAlerts.delete(selected);
                            renderAlerts([{event: 'Test warning 1'}], 'different-city');
                        }""")
                        self.assertFalse(page.locator("#warning-tray").evaluate("e => e.inert"))
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.evaluate("renderAlerts(window.drawerTestAlerts, selected)")
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.evaluate("""() => {
                            notice(''); document.querySelector('#config-warning').hidden = true;
                            document.querySelector('#worker-warning').hidden = true;
                            document.querySelector('#warning-collapse').focus();
                            renderAlerts([], selected);
                        }""")
                        self.assertTrue(page.locator("#warning-tray").evaluate("e => e.inert"))
                        self.assertEqual(page.evaluate("document.activeElement.id"), "query")
                        page.set_viewport_size({"width": 1366, "height": 768})
                        page.reload(wait_until="networkidle")
                        self.assertEqual(page.locator('#live-tile-pin').count(), 0)
                        self.assertEqual(page.locator('#tile').count(), 0)
                        self.assertEqual(
                            page.evaluate("cityDisplayName('San Jose, Santa Clara County, California, United States')"),
                            "San Jose, CA",
                        )
                        self.assertEqual(
                            page.evaluate("cityDisplayName('London, Ontario, Canada')"), "London, Ontario, Canada"
                        )
                        self.assertEqual(
                            page.evaluate("""() => cityChoiceNames([
                                {id: 1, name: 'Franklin Township, Somerset County, New Jersey, United States'},
                                {id: 2, name: 'Franklin Township, Gloucester County, New Jersey, United States'},
                                {id: 3, name: 'San Jose, Santa Clara County, California, United States'},
                            ])"""),
                            [
                                "Franklin Township, Somerset County, NJ",
                                "Franklin Township, Gloucester County, NJ",
                                "San Jose, CA",
                            ],
                        )
                        self.assertEqual(
                            page.evaluate("""() => {
                                const original = config.cities;
                                const towns = [
                                    {id: 'one', name: 'Franklin Township, Somerset County, New Jersey, United States'},
                                    {id: 'two', name: 'Franklin Township, Gloucester County, New Jersey, United States'},
                                ];
                                try { config.cities = towns; return towns.map(savedCityName); }
                                finally { config.cities = original; }
                            }"""),
                            ["Franklin Township, Somerset County, NJ", "Franklin Township, Gloucester County, NJ"],
                        )
                        self.assertEqual(
                            page.evaluate("""() => {
                                const original = window.cityChoiceNames;
                                let calls = 0;
                                window.cityChoiceNames = (...args) => { calls++; return original(...args); };
                                try { renderCities(); return calls; }
                                finally { window.cityChoiceNames = original; }
                            }"""),
                            1,
                        )
                        self.assertEqual(page.locator("footer").evaluate("el => getComputedStyle(el).textAlign"), "right")
                        self.assertEqual(page.locator("main").evaluate("el => getComputedStyle(el).display"), "flex")
                        gear = page.locator("#settings-open svg")
                        self.assertEqual(gear.get_attribute("viewBox"), "0 0 24 24")
                        for light in (False, True):
                            page.evaluate("(light) => document.body.classList.toggle('light', light)", light)
                            self.assertTrue(gear.is_visible())
                            self.assertEqual(gear.evaluate("el => getComputedStyle(el).stroke"), page.locator("#settings-open").evaluate("el => getComputedStyle(el).color"))
                        self.assertEqual(page.get_by_role("button", name="Fahrenheit (°F)").get_attribute("aria-pressed"), "true")
                        page.get_by_role("button", name="Celsius (°C)").click()
                        page.wait_for_function("""() => document.querySelector('[data-dock-units="metric"]').getAttribute('aria-pressed') === 'true'""")
                        page.get_by_role("button", name="Night mode").click()
                        page.wait_for_function("""() => document.querySelector('[data-dock-theme="dark"]').getAttribute('aria-pressed') === 'true'""")
                        page.get_by_role("button", name="Settings", exact=True).click()
                        self.assertTrue(page.locator('#settings input[name="units"][value="metric"]').is_checked())
                        self.assertTrue(page.locator('#settings input[name="theme"][value="dark"]').is_checked())
                        page.locator('#settings input[name="units"][value="imperial"]').check(force=True)
                        page.wait_for_function("""() => document.querySelector('[data-dock-units="imperial"]').getAttribute('aria-pressed') === 'true'""")
                        page.locator('#settings input[name="theme"][value="light"]').check(force=True)
                        page.wait_for_function("""() => document.querySelector('[data-dock-theme="light"]').getAttribute('aria-pressed') === 'true'""")
                        page.locator("#settings-close").click()
                        for width in (240, 450):
                            page.evaluate("(width) => document.querySelector('.layout').style.setProperty('--sidebar-width', width + 'px')", width)
                            overflow = page.locator(".side-actions").evaluate("""el => {
                                const parent = el.getBoundingClientRect();
                                return [...el.children].some(child => {
                                    const rect = child.getBoundingClientRect();
                                    return rect.left < parent.left - 1 || rect.right > parent.right + 1;
                                });
                            }""")
                            self.assertFalse(overflow, f"dock overflows at {width}px")
                        page.evaluate("document.querySelector('.layout').style.removeProperty('--sidebar-width')")
                        selections = []
                        candidates = [
                            {"id": 1, "name": "Springfield, Illinois, United States"},
                            {"id": 2, "name": "Springfield, Massachusetts, United States"},
                        ]
                        labels = ["Springfield, IL", "Springfield, MA"]
                        def mock_search(route):
                            query = route.request.post_data_json["query"]
                            route.fulfill(json={"results": [] if query == "Nowhere" else candidates[:1] if query == "Single" else candidates})
                        def mock_choice(route):
                            selections.append(route.request.post_data_json["id"])
                            route.fulfill(status=502, json={"detail": "Test selection received"})
                        page.route("**/api/city-search", mock_search)
                        page.route("**/api/cities/choose", mock_choice)
                        page.locator("#query").fill("Springfield")
                        page.locator("#search button").click()
                        page.get_by_role("dialog", name="Choose a location").wait_for(state="visible")
                        self.assertEqual(selections, [])
                        self.assertTrue(page.get_by_role("button", name=labels[0]).evaluate("(el) => document.activeElement === el"))
                        clearance = page.get_by_role("button", name=labels[0]).evaluate("""el => {
                            const button = el.getBoundingClientRect(), list = el.parentElement.getBoundingClientRect();
                            return Math.min(button.left - list.left, list.right - button.right, button.top - list.top);
                        }""")
                        self.assertGreaterEqual(clearance, 2)
                        page.keyboard.press("Escape")
                        page.get_by_role("dialog", name="Choose a location").wait_for(state="hidden")
                        page.wait_for_function("() => !document.querySelector('#search button').disabled")
                        self.assertEqual(selections, [])
                        self.assertEqual(page.locator("#query").input_value(), "")
                        self.assertNotIn("Looking up city", page.locator("#notice").inner_text())
                        page.locator("#query").fill("Springfield")
                        page.locator("#search button").click()
                        page.get_by_role("dialog", name="Choose a location").get_by_role("button", name="Cancel").click()
                        page.wait_for_function("() => !document.querySelector('#search button').disabled")
                        self.assertEqual(page.locator("#query").input_value(), "")
                        self.assertNotIn("Looking up city", page.locator("#notice").inner_text())
                        self.assertEqual(selections, [])
                        page.locator("#query").fill("Springfield")
                        page.locator("#search button").click()
                        page.get_by_role("dialog", name="Choose a location").wait_for(state="visible")
                        page.evaluate("notice('A different notice (E_TEST)')")
                        page.keyboard.press("Escape")
                        page.wait_for_function("() => !document.querySelector('#search button').disabled")
                        self.assertEqual(page.locator("#query").input_value(), "")
                        self.assertIn("A different notice", page.locator("#notice").inner_text())
                        page.locator("#query").fill("Springfield")
                        page.locator("#search button").click()
                        page.get_by_role("dialog", name="Choose a location").wait_for(state="visible")
                        page.keyboard.press("ArrowDown")
                        self.assertTrue(page.get_by_role("button", name=labels[1]).evaluate("(el) => document.activeElement === el"))
                        page.keyboard.press("ArrowUp")
                        self.assertTrue(page.get_by_role("button", name=labels[0]).evaluate("(el) => document.activeElement === el"))
                        page.keyboard.press("ArrowDown")
                        page.keyboard.press("Enter")
                        page.wait_for_function("() => !document.querySelector('#search button').disabled")
                        self.assertEqual(selections, [2])
                        page.locator("#query").fill("Nowhere")
                        page.locator("#search button").click()
                        page.wait_for_function("() => !document.querySelector('#search button').disabled")
                        self.assertIn("No matching locations", page.locator("#notice").inner_text())
                        page.locator("#query").fill("Single")
                        page.locator("#search button").click()
                        page.wait_for_function("() => !document.querySelector('#search button').disabled")
                        self.assertEqual(selections, [2, 1])
                        page.unroute("**/api/city-search", mock_search)
                        page.unroute("**/api/cities/choose", mock_choice)
                        colors = page.evaluate("""() => {
                            const values = [0, 19, 20, 49, 50, 74, 75, 100];
                            renderChart(values.map((value, i) => ({
                                date: `2026-11-${String(20 + i).padStart(2, '0')}`,
                                high: 70, low: 50, precipitation_probability: value
                            })), 'imperial');
                            return [...document.querySelectorAll('.chart-precipitation-bar')]
                                .map(bar => [bar.getAttribute('fill'), bar.getAttribute('stroke')]);
                        }""")
                        self.assertEqual(colors, [
                            ['#93c5fd', None], ['#93c5fd', None], ['#60a5fa', None], ['#60a5fa', None],
                            ['#3b82f6', None], ['#3b82f6', None], ['#1d4ed8', None], ['#1d4ed8', None],
                        ])
                        self.assertEqual(float(page.locator('.chart-temperature-tick').last.get_attribute('y')), 139)
                        unit_box = page.locator('.chart-temperature-unit').bounding_box()
                        top_tick_box = page.locator('.chart-temperature-tick').first.bounding_box()
                        self.assertLessEqual(unit_box['y'] + unit_box['height'], top_tick_box['y'])
                        self.assertEqual(float(page.locator('.chart-precipitation-bar').last.get_attribute('y')), 170)
                        page.evaluate("document.body.classList.remove('light')")
                        self.assertEqual(page.locator('.chart-precipitation-bar').last.evaluate("el => getComputedStyle(el).fill"), "rgb(29, 78, 216)")
                        page.evaluate("document.body.classList.add('light')")
                        self.assertEqual(page.locator('.chart-precipitation-bar').last.evaluate("el => getComputedStyle(el).fill"), "rgb(29, 78, 216)")
                        page.reload(wait_until="networkidle")
                        hits = page.locator(".chart-hit")
                        self.assertEqual(hits.count(), 2)
                        self.assertEqual(
                            page.locator(".chart-temperature-tick").all_text_contents(), ["80°", "70°", "60°", "50°"]
                        )
                        self.assertEqual(page.locator(".chart-legend").inner_text().strip(), "● High ● Low")
                        rain = page.locator('svg [aria-label="Precipitation probability (%)"]')
                        self.assertEqual(rain.locator('text').count(), 0)
                        alignment = rain.evaluate("""el => {
                            const drop = el.getBoundingClientRect();
                            const svg = el.ownerSVGElement.getBoundingClientRect();
                            return [drop.y + drop.height / 2, svg.y + svg.height * 185 / 230];
                        }""")
                        self.assertAlmostEqual(*alignment, delta=1)
                        rain.focus()
                        self.assertEqual(page.locator(".instant-tip").inner_text(), "Precipitation probability (%)")
                        self.assertTrue(page.locator(".instant-tip").is_visible())
                        self.assertGreaterEqual(float(hits.nth(0).get_attribute("x")), 44)
                        self.assertEqual(hits.nth(0).get_attribute("y"), "0")
                        self.assertEqual(hits.nth(0).get_attribute("height"), "210")
                        self.assertEqual(page.locator(".chart-temperature-unit").text_content(), "°F")
                        self.assertEqual(page.locator("#chart circle").count(), 4)
                        self.assertEqual(page.locator('#chart line[stroke-dasharray="3 3"]').count(), 4)
                        hits.nth(0).scroll_into_view_if_needed()
                        hits.nth(0).focus()
                        page.wait_for_function("""() => {
                            const svg = document.querySelector('#chart svg').getBoundingClientRect();
                            const tip = document.querySelector('.instant-tip').getBoundingClientRect();
                            return Math.abs((tip.top + tip.bottom) / 2 - (svg.top + svg.height * 152.5 / 230)) < 1;
                        }""", timeout=3000)
                        bounds = page.evaluate('''() => {
                            const svg = document.querySelector('#chart svg').getBoundingClientRect();
                            const tip = document.querySelector('.instant-tip').getBoundingClientRect();
                            return {svgTop: svg.top, svgHeight: svg.height, tipTop: tip.top, tipBottom: tip.bottom};
                        }''')
                        self.assertAlmostEqual((bounds['tipTop'] + bounds['tipBottom']) / 2, bounds['svgTop'] + bounds['svgHeight'] * 152.5 / 230, delta=1)
                        self.assertGreaterEqual(bounds['tipTop'], bounds['svgTop'] + bounds['svgHeight'] * 138 / 230)
                        self.assertLessEqual(bounds['tipBottom'], bounds['svgTop'] + bounds['svgHeight'] * 170 / 230)
                        hits.nth(1).hover(force=True)
                        self.assertEqual(page.locator('.instant-tip').inner_text(), hits.nth(1).get_attribute('aria-label'))
                        page.keyboard.press("ArrowRight")
                        self.assertTrue(hits.nth(1).evaluate("(element) => document.activeElement === element"))
                        page.set_viewport_size({"width": 390, "height": 844})
                        hits.nth(1).evaluate("e => e.blur()")
                        page.locator("#chart").evaluate("e => e.scrollIntoView({block: 'center'})")
                        hits.nth(0).scroll_into_view_if_needed()
                        page.wait_for_timeout(300)
                        hits.nth(0).focus()
                        page.wait_for_function("""() => {
                            const svg = document.querySelector('#chart svg').getBoundingClientRect();
                            const tip = document.querySelector('.instant-tip').getBoundingClientRect();
                            return Math.abs((tip.top + tip.bottom) / 2 - (svg.top + svg.height * 152.5 / 230)) < 1;
                        }""")
                        bounds = page.evaluate('''() => {
                            const svg = document.querySelector('#chart svg').getBoundingClientRect();
                            const tip = document.querySelector('.instant-tip').getBoundingClientRect();
                            return {svgTop: svg.top, svgHeight: svg.height, tipTop: tip.top, tipBottom: tip.bottom};
                        }''')
                        self.assertAlmostEqual((bounds['tipTop'] + bounds['tipBottom']) / 2, bounds['svgTop'] + bounds['svgHeight'] * 152.5 / 230, delta=1)
                        page.set_viewport_size({"width": 1366, "height": 768})
                        page.get_by_role("button", name="Dismiss advisory").click()
                        page.wait_for_function("() => document.querySelectorAll('#alerts .advisory').length === 0")
                        other = browser.new_page()
                        other.goto(url, wait_until="networkidle")
                        self.assertEqual(other.locator("#alerts .advisory").count(), 0)
                        page.evaluate(
                            "city => localStorage.setItem('dweather-dismissed-advisories', "
                            "JSON.stringify({[city]: [JSON.stringify(['Flood', 'old wording', null, null])]}))",
                            city.id,
                        )
                        page.reload(wait_until="networkidle")
                        saved = json.loads((root / "dismissals.json").read_text(encoding="utf-8"))
                        self.assertIn('["Flood",null,null,null]', saved["alerts"][city.id])
                        self.assertIsNone(page.evaluate("localStorage.getItem('dweather-dismissed-advisories')"))
                        page.locator("#settings-open").click()
                        self.assertEqual(page.get_by_role("tab", name="Appearance").get_attribute("aria-selected"), "true")
                        self.assertTrue(page.locator('input[name="clock_format"][value="system"]').is_checked())
                        page.locator('label:has(input[name="clock_format"][value="24h"])').click()
                        page.wait_for_function("() => config.clock_format === '24h'")
                        self.assertEqual(page.evaluate("formatWallTime('2026-01-01T15:45:00')"), "15:45")
                        self.assertEqual(page.evaluate("formatWallTime('00:05:00')"), "00:05")
                        self.assertEqual(page.evaluate("formatWallTime('13:00:00', true)"), "1300h")
                        self.assertEqual(page.evaluate("formatWallTime('00:00:00', true)"), "0000h")
                        self.assertEqual(page.evaluate("""() => {
                            const el = document.createElement('span');
                            el.className = 'hour-time';
                            document.body.append(el);
                            const value = getComputedStyle(el).whiteSpace;
                            el.remove();
                            return value;
                        }"""), "nowrap")
                        self.assertIn(":", page.locator("#clock-format-preview").inner_text())
                        page.locator('label:has(input[name="clock_format"][value="12h"])').click()
                        page.wait_for_function("() => config.clock_format === '12h'")
                        self.assertIn("3:45", page.evaluate("formatWallTime('2026-01-01T15:45:00')"))
                        self.assertIn("12:05", page.evaluate("formatWallTime('00:05:00')"))
                        self.assertEqual(page.evaluate("formatWallTime('13:00:00', true)"), "1pm")
                        self.assertEqual(page.evaluate("formatWallTime('00:00:00', true)"), "12am")
                        page.locator('label:has(input[name="clock_format"][value="system"])').click()
                        page.wait_for_function("() => config.clock_format === 'system'")
                        self.assertEqual(page.evaluate("""() => {
                            const expected = new Intl.DateTimeFormat(undefined, {
                                hour: 'numeric', minute: '2-digit', timeZone: 'UTC'
                            }).format(new Date(Date.UTC(2000, 0, 1, 15, 45)));
                            return formatWallTime('15:45:00') === expected;
                        }"""), True)
                        other_locale = browser.new_page(locale="de-DE")
                        other_locale.goto(url, wait_until="networkidle")
                        self.assertEqual(other_locale.evaluate("formatWallTime('15:45:00')"), "15:45")
                        other_locale.close()
                        initial_top = page.locator("#settings").bounding_box()["y"]
                        initial_height = page.locator("#settings").bounding_box()["height"]
                        for tab_name in ("Locations & API", "Alerts & Notices", "Refresh & Startup", "Appearance"):
                            page.get_by_role("tab", name=tab_name).click()
                            self.assertAlmostEqual(page.locator("#settings").bounding_box()["y"], initial_top, delta=1)
                            self.assertAlmostEqual(page.locator("#settings").bounding_box()["height"], initial_height, delta=1)
                        page.get_by_role("tab", name="Appearance").focus()
                        page.keyboard.press("ArrowDown")
                        self.assertEqual(page.get_by_role("tab", name="Locations & API").get_attribute("aria-selected"), "true")
                        page.keyboard.press("ArrowUp")
                        self.assertEqual(page.get_by_role("tab", name="Appearance").get_attribute("aria-selected"), "true")
                        page.set_viewport_size({"width": 390, "height": 844})
                        self.assertTrue(page.evaluate("""() => {
                            const card = document.createElement('div');
                            card.className = 'hour';
                            const label = document.createElement('span');
                            label.className = 'hour-time';
                            label.textContent = '0000h';
                            card.append(label);
                            document.querySelector('#hours').append(card);
                            const fits = label.scrollWidth <= label.clientWidth;
                            card.remove();
                            return fits;
                        }"""))
                        self.assertEqual(
                            page.locator(".settings-grid").evaluate(
                                "e => getComputedStyle(e).gridTemplateColumns.split(' ').length"
                            ),
                            1,
                        )
                        self.assertEqual(
                            page.locator("#settings").evaluate("e => e.scrollWidth <= e.clientWidth"), True
                        )
                        page.set_viewport_size({"width": 1366, "height": 768})
                        page.mouse.click(5, 5)
                        self.assertFalse(page.locator("#settings").evaluate("e => e.open"))
                        page.locator("#settings-open").click()
                        self.assertTrue(page.locator('input[name="weather_background"][value="cards"]').is_checked())
                        dims = page.locator("#settings").evaluate(
                            "e => ({height: e.clientHeight, scroll: e.scrollHeight})"
                        )
                        self.assertEqual(dims["height"], dims["scroll"])
                        page.wait_for_function(
                            "() => document.querySelector('.hero').classList.contains('weather-art')"
                        )
                        page.locator('label:has(input[name="weather_background"][value="off"])').click()
                        page.wait_for_function(
                            "() => !document.querySelector('.hero').classList.contains('weather-art') && "
                            "!document.body.classList.contains('weather-page')"
                        )
                        page.locator('label:has(input[name="weather_background"][value="cards"])').click()
                        page.wait_for_function(
                            "() => document.querySelector('.hero').classList.contains('weather-art') && "
                            "!document.body.classList.contains('weather-page')"
                        )
                        page.locator('label:has(input[name="weather_background"][value="page"])').click()
                        page.wait_for_function(
                            "() => document.body.classList.contains('weather-page') && "
                            "!document.querySelector('.hero').classList.contains('weather-art')"
                        )
                        page.evaluate(
                            "window.savedPlan = currentArtwork; applyArtwork({sky: 'missing-asset', overlays: []})"
                        )
                        page.wait_for_function("() => !document.body.classList.contains('weather-page')")
                        page.evaluate("applyArtwork(window.savedPlan)")
                        page.wait_for_function("() => document.body.classList.contains('weather-page')")
                        page.evaluate("window.savedCity = selected; selected = null; renderArtwork()")
                        self.assertFalse(page.locator("body").evaluate("e => e.classList.contains('weather-page')"))
                        page.evaluate("selected = window.savedCity; renderArtwork()")
                        page.wait_for_function("() => document.body.classList.contains('weather-page')")
                        page.reload(wait_until="networkidle")
                        page.wait_for_function("() => document.body.classList.contains('weather-page')")
                        page.locator("#settings-open").click()
                        self.assertTrue(page.locator('input[name="weather_background"][value="page"]').is_checked())
                        page.get_by_role("tab", name="Locations & API").click()
                        self.assertEqual(page.locator("#settings-key").get_attribute("aria-invalid"), "true")
                        self.assertIn("Required", page.locator("#settings-key-status").inner_text())
                        page.route("**/api/key/verify", lambda route: route.fulfill(json={"status": "valid"}))
                        page.evaluate("async () => { config.api_key_set = true; await verifyKeyStatus(); }")
                        self.assertIn("Valid key detected", page.locator("#settings-key-status").inner_text())
                        self.assertEqual(page.locator("#settings-key").get_attribute("aria-invalid"), "false")
                        page.unroute("**/api/key/verify")
                        page.evaluate("config.api_key_set = false; config.api_key_status = 'missing'; updateKeyStatus()")
                        page.get_by_role("tab", name="Appearance").click()
                        page.locator('label:has(input[name="weather_background"][value="cards"])').click()
                        page.wait_for_function(
                            "() => document.querySelector('.hero').classList.contains('weather-art') && "
                            "!document.body.classList.contains('weather-page')"
                        )
                        self.assertEqual(page.locator("#remove-city").count(), 0)
                        self.assertEqual(page.locator("#settings-status").inner_text(), "")
                        page.locator("#settings-close").click()
                        page.locator(".city-row").first.hover()
                        page.locator(".city-remove").first.click()
                        confirm = page.get_by_role("dialog").filter(has_text="Remove city?")
                        self.assertTrue(
                            confirm.get_by_role("button", name="Cancel").evaluate(
                                "(element) => document.activeElement === element"
                            )
                        )
                        confirm.get_by_role("button", name="Cancel").click()
                        page.locator("#settings-open").click()
                        page.get_by_role("tab", name="Refresh & Startup").click()
                        page.locator("#idle-minutes").fill("15")
                        page.locator("#idle-minutes").dispatch_event("change")
                        deadline = time.monotonic() + 5
                        while json.loads((root / "config.json").read_text())["idle_shutdown_minutes"] != 15:
                            if time.monotonic() >= deadline:
                                self.fail("Setting was not saved on change")
                            time.sleep(0.05)
                        self.assertEqual(len(json.loads((root / "config.json").read_text())["cities"]), 1)
                        for toggle in ("background-refresh", "warning-notifications"):
                            page.locator(f"#{toggle}").check()
                            page.wait_for_function(
                                "() => document.querySelector('#settings-status').dataset.state === 'saved'"
                            )
                            self.assertEqual(page.locator("#idle-minutes").input_value(), "0")
                            self.assertTrue(page.locator("#idle-minutes").is_disabled())
                            self.assertEqual(json.loads((root / "config.json").read_text())["idle_shutdown_minutes"], 0)
                            if toggle == "warning-notifications":
                                deadline = time.monotonic() + 10
                                while not (root / "alert-state.json").is_file():
                                    if time.monotonic() >= deadline:
                                        self.fail("The worker did not record a sent warning")
                                    time.sleep(0.05)
                                sent = [json.loads(line) for line in (root / TOAST_LOG).read_text(
                                    encoding="utf-8"
                                ).splitlines()]
                                self.assertEqual(sent, [{"city": city.name, "event": "Wind Advisory"}])
                            page.locator(f"#{toggle}").uncheck()
                            page.wait_for_function(
                                "() => document.querySelector('#settings-status').dataset.state === 'saved'"
                            )
                            self.assertEqual(page.locator("#idle-minutes").input_value(), "60")
                            page.locator("#idle-minutes").fill("15")
                            page.locator("#idle-minutes").dispatch_event("change")
                            page.wait_for_function(
                                "() => document.querySelector('#settings-status').dataset.state === 'saved'"
                            )
                        page.get_by_role("tab", name="Alerts & Notices").click()
                        page.locator("#auto-dismiss-seconds").fill("0")
                        page.locator("#auto-dismiss-seconds").dispatch_event("change")
                        page.locator("#auto-dismiss-seconds").blur()
                        page.wait_for_function(
                            "() => document.querySelector('#settings-status').dataset.state === 'saved'"
                        )
                        self.assertEqual(json.loads((root / "config.json").read_text())["auto_dismiss_seconds"], 0)
                        self.assertEqual(page.locator("#auto-dismiss").count(), 0)
                        page.get_by_role("tab", name="Refresh & Startup").click()
                        page.route(
                            "**/api/settings",
                            lambda route: route.fulfill(
                                status=400, json={"detail": "Rejected", "action": "Try again", "code": "E_INPUT"}
                            ),
                        )
                        page.locator("#idle-minutes").fill("30")
                        page.locator("#idle-minutes").dispatch_event("change")
                        page.wait_for_function(
                            "() => document.querySelector('#settings-status').dataset.state === 'error'"
                        )
                        self.assertEqual(page.locator("#idle-minutes").input_value(), "15")
                        self.assertFalse(page.locator("#settings-error").is_hidden())
                        page.unroute("**/api/settings")

                        def fail_first(route):
                            if route.request.post_data_json.get("idle_shutdown_minutes") == 30:
                                route.fulfill(status=400, json={"detail": "Rejected", "code": "E_INPUT"})
                            else:
                                route.continue_()

                        page.route("**/api/settings", fail_first)
                        page.locator("#idle-minutes").evaluate("""e => {
                            e.value = '30'; e.dispatchEvent(new Event('change', {bubbles: true}));
                            e.value = '45'; e.dispatchEvent(new Event('change', {bubbles: true}));
                        }""")
                        page.wait_for_function(
                            "() => document.querySelector('#settings-status').dataset.state === 'saved'"
                        )
                        self.assertEqual(page.locator("#idle-minutes").input_value(), "45")
                        self.assertEqual(json.loads((root / "config.json").read_text())["idle_shutdown_minutes"], 45)
                        page.unroute("**/api/settings")
                        page.locator("#idle-minutes").fill("15")
                        page.locator("#idle-minutes").dispatch_event("change")
                        page.wait_for_function(
                            "() => document.querySelector('#settings-status').dataset.state === 'saved'"
                        )
                        page.get_by_role("tab", name="Alerts & Notices").click()
                        page.locator("#auto-dismiss-seconds").fill("1")
                        page.locator("#auto-dismiss-seconds").dispatch_event("change")
                        deadline = time.monotonic() + 5
                        while json.loads((root / "config.json").read_text())["auto_dismiss_seconds"] != 1:
                            if time.monotonic() >= deadline:
                                self.fail("Auto-dismiss setting was not saved")
                            time.sleep(0.05)
                        page.locator("#settings").press("Escape")
                        if page.get_by_role("button", name="Show weather warnings").get_attribute("aria-expanded") == "true":
                            page.get_by_role("button", name="Show weather warnings").click()
                        page.get_by_role("button", name="Show weather warnings").click()
                        page.wait_for_function("() => document.querySelectorAll('#alerts .advisory').length === 1")
                        page.wait_for_function("() => document.querySelectorAll('#alerts .advisory').length === 0")
                        self.assertTrue(json.loads((root / "dismissals.json").read_text())["alerts"][city.id])
                        page.evaluate("notice('Action needed. Fix the issue. (E_AUTH)')")
                        page.wait_for_timeout(1200)
                        self.assertIn("E_AUTH", page.locator("#notice").inner_text())
                    finally:
                        browser.close()
            finally:
                if process.poll() is None:
                    try:
                        token = json.loads((root / f".dweather-control-{port}.json").read_text())["token"]
                        request = Request(
                            url + "/api/control/stop", method="POST", headers={"X-dWeather-Control": token}
                        )
                        with urlopen(request, timeout=2):
                            pass
                        process.wait(timeout=10)
                    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                        process.terminate()
                        process.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
