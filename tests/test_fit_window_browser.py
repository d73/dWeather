"""Headless regression checks for fitting stacked forecast charts."""

import re
from copy import deepcopy
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from browser_helpers import chrome_path
from playwright.sync_api import expect, sync_playwright

from dweather.config import Config
from dweather.layout_profiles import read_profile, validate_profile
from dweather.models import City

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT = PROJECT / "config" / "layouts" / "default.json"
FITTED = re.compile(r"(?:^| )window-fit(?: |$)")


@pytest.mark.parametrize("value", [True, False, 0, 1, "true", None, {}])
def test_fit_window_requires_boolean(value):
    profile = read_profile(DEFAULT)
    profile["display"]["fit_window"] = value
    if isinstance(value, bool):
        assert validate_profile(profile)["display"]["fit_window"] is value
    else:
        with pytest.raises(ValueError, match="display.fit_window must be a boolean"):
            validate_profile(profile)
    del profile["display"]["fit_window"]
    assert "fit_window" not in validate_profile(profile)["display"]


def stacked_profile(default):
    profile = deepcopy(default)
    profile["profile"] = "Stacked"
    city, dashboard = profile["display"]["columns"]
    city.pop("default_size_px")
    city["default_size_percent"] = 20
    current, hourly, outlook = dashboard["rows"]
    _, daily, sky = outlook["columns"]
    sky.pop("default_size_weight")
    sky["default_size_percent"] = 30
    hourly.update(presentation="chart", default_size_percent=50)
    daily.update(default_size_percent=50)
    daily.pop("default_size_weight")
    current["default_size_percent"] = 10
    dashboard["rows"] = [current, {"default_size_percent": 90, "columns": [{"rows": [hourly, daily]}, sky]}]
    profile["datasets"][hourly["dataset"]]["count"] = 72
    profile["datasets"][daily["dataset"]]["count"] = 14
    profile["display"]["fit_window"] = True
    return validate_profile(profile)


@pytest.mark.integration
def test_stacked_charts_fit_and_reflow(tmp_path):
    chrome = chrome_path()
    if chrome is None:
        pytest.skip("Chrome not installed")

    default = read_profile(DEFAULT)
    stacked = stacked_profile(default)
    omitted = deepcopy(default)
    omitted["profile"] = "Omitted"
    del omitted["display"]["fit_window"]

    city = City("Example City", 10, 20)
    config = {**asdict(Config(home_city=city.id, clock_format="24h", theme="dark")),
              "cities": [{**asdict(city), "id": city.id}], "api_key_set": False, "api_key_status": "missing"}
    probabilities = [0, 4, 10, 50, 100, 5, 15, 25, 40, 2, 0, 0]
    hours = [{"time": f"{hour:02d}:00:00", "temperature": 55 + hour,
              "precipitation_probability": probabilities[hour % len(probabilities)],
              "icon": "clear-night" if hour < 6 or hour > 20 else "partly-cloudy-day"} for hour in range(24)]
    days = [{"date": str(date.today() + timedelta(days=day)), "high": 93 + day, "low": 75,
             "precipitation_probability": probabilities[day % len(probabilities)], "hours": hours} for day in range(14)]
    current = {"temperature": 64, "conditions": "Partly cloudy", "humidity": 56, "dew_point": 48,
               "pressure": 1012, "wind_speed": 8, "cloud_cover": 35, "visibility": 9}
    weather = {"weather": {"days": days, "current": current, "alerts": [], "timezone": "UTC"},
               "updated_at": 0, "stale": False}

    def serve(route):
        path = urlsplit(route.request.url).path
        web = PROJECT / "dweather" / "web"
        if path == "/":
            route.fulfill(path=web / "index.html")
        elif path.startswith("/static/") and (file := web / Path(path).name).is_file():
            route.fulfill(path=file, content_type="text/css" if file.suffix == ".css" else None)
        elif path == "/api/bootstrap":
            route.fulfill(json={"token": "test", "config": config, "weather": weather,
                                "layout_profiles": [default, omitted, stacked],
                                "dismissals": {"notices": [], "alerts": {}}})
        elif path == "/api/config":
            route.fulfill(json=config)
        elif path == "/api/background-status":
            route.fulfill(json={"error": None})
        else:
            route.fulfill(status=404)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch_persistent_context(
            tmp_path / "chrome", headless=True, executable_path=str(chrome),
            args=["--force-device-scale-factor=1"], ignore_default_args=["--hide-scrollbars"],
            viewport={"width": 1280, "height": 720},
        )
        page = browser.pages[0]
        page.route("https://dweather.test/**", serve)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("https://dweather.test/")

        def select(name):
            page.get_by_role("button", name="Settings").click()
            page.get_by_label("Layout", exact=True).select_option(name)
            page.get_by_role("button", name="Close settings").click()

        shell = page.locator(".layout")
        selector = page.locator("#layout-profile-status")
        expect(selector).to_have_text("Using: default")
        expect(page.locator("#hours .hour")).to_have_count(24)
        select(omitted["profile"])
        expect(page.locator("#hours .hour")).to_have_count(24)
        expect(page.locator(".window-fit")).to_have_count(0)
        select(stacked["profile"])

        hourly = page.locator(".chart svg").filter(has=page.locator('.chart-hit[data-point="71"]'))
        daily = page.locator('.chart svg[aria-label="14-day forecast chart"]')
        expect(hourly).to_be_visible()
        expect(daily).to_be_visible()

        def check_chart_marks(chart, count, fitted):
            marks = chart.evaluate("""svg => {
                const bars = [...svg.querySelectorAll(".chart-precipitation-bar")].map(rect => ({
                    x: rect.x.baseVal.value, width: rect.width.baseVal.value,
                    height: rect.height.baseVal.value, radius: rect.rx.baseVal.value,
                    bottom: rect.y.baseVal.value + rect.height.baseVal.value,
                }));
                const labels = [...svg.querySelectorAll(".chart-time-label")].map(label => {
                    const box = label.getBBox();
                    return {text: label.textContent, left: box.x, right: box.x + box.width};
                });
                const axis = [...svg.querySelectorAll(".chart-temperature-unit, .chart-temperature-tick")]
                    .map(label => {
                        const box = label.getBBox();
                        return {left: box.x, top: box.y, bottom: box.y + box.height};
                    });
                return {bars, labels, axis};
            }""")
            bars, labels, axis = marks["bars"], marks["labels"], marks["axis"]
            assert len(bars) == count
            full_height = bars[4]["height"]
            assert full_height > 0
            for index, bar in enumerate(bars):
                probability = probabilities[index % len(probabilities)]
                assert bar["height"] == pytest.approx(full_height * (probability / 100), abs=0.001)
                assert bar["bottom"] == pytest.approx(bars[0]["bottom"], abs=0.001)
                assert bar["radius"] <= min(bar["height"], bar["width"]) / 6 + 0.001
            assert all(left["x"] + left["width"] < right["x"] for left, right in zip(bars[:-1], bars[1:], strict=True))
            assert len(labels) > 1
            assert all(left["right"] + 3 < right["left"] for left, right in zip(labels[:-1], labels[1:], strict=True))
            if count == 72:
                assert all(re.match(r"\d{4}h .+", label["text"]) for label in labels)
            if fitted:
                assert all(label["left"] >= 0 for label in axis)
                assert all(top["bottom"] <= bottom["top"] for top, bottom in zip(axis[:-1], axis[1:], strict=True))
            return full_height

        for width, height in ((1280, 720), (1440, 900)):
            old_viewport = page.viewport_size
            old_view_box = hourly.get_attribute("viewBox")
            page.set_viewport_size({"width": width, "height": height})
            expect(shell).to_have_class(FITTED)
            if old_viewport["width"] != width:
                expect(hourly).not_to_have_attribute("viewBox", old_view_box)
            assert page.evaluate("""() => {
                const page = document.documentElement;
                return page.scrollHeight === page.clientHeight && page.scrollWidth === page.clientWidth;
            }""")
            expect(hourly).to_be_visible()
            first, second = hourly.bounding_box(), daily.bounding_box()
            sky = page.locator(".sun-sky").bounding_box()
            assert first and second and sky, (first, second, sky)
            assert first["y"] + first["height"] < second["y"] and first["x"] + first["width"] < sky["x"]
            for chart, count in ((hourly, 72), (daily, 14)):
                expect(chart.locator(".chart-hit")).to_have_count(count)
                expect(chart.locator('[tabindex="0"]')).to_have_count(1)
                assert chart.evaluate("""svg =>
                    Math.abs(svg.viewBox.baseVal.height - svg.clientHeight) <= 1 &&
                    Math.abs(svg.viewBox.baseVal.width - svg.clientWidth) <= 1 &&
                    svg.parentElement.scrollWidth === svg.parentElement.clientWidth
                """)
                assert chart.locator(".chart-temperature-tick").first.get_attribute("font-size") == "14"
            hourly_scale = check_chart_marks(hourly, 72, fitted=True)
            daily_scale = check_chart_marks(daily, 14, fitted=True)
            assert hourly_scale == pytest.approx(daily_scale, abs=1.0)

        hourly.locator('[tabindex="0"]').focus()
        page.keyboard.press("End")
        expect(hourly.locator('[data-point="71"]')).to_be_focused()
        page.keyboard.press("ArrowLeft")
        expect(hourly.locator('[data-point="70"]')).to_be_focused()
        tip = page.get_by_role("tooltip")
        expect(tip).to_be_visible()
        page.keyboard.press("Home")
        expect(hourly.locator('[data-point="0"]')).to_be_focused()
        page.keyboard.press("ArrowRight")
        expect(hourly.locator('[data-point="1"]')).to_be_focused()
        page.keyboard.press("Tab")
        expect(daily.locator('[data-point="0"]')).to_be_focused()
        hourly.locator('[data-point="71"]').hover()
        expect(tip).to_have_text(hourly.locator('[data-point="71"]').get_attribute("aria-label"))
        box = tip.bounding_box()
        assert 0 <= box["x"] <= box["x"] + box["width"] <= 1440
        assert 0 <= box["y"] <= box["y"] + box["height"] <= 900

        session = page.context.new_cdp_session(page)
        session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
        expect(page.locator(".window-fit")).to_have_count(0)
        assert page.evaluate("visualViewport.scale") == 2
        session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1})
        expect(shell).to_have_class(FITTED)

        for width, height in ((1280, 420), (720, 720), (640, 360)):
            page.set_viewport_size({"width": width, "height": height})
            expect(page.locator(".window-fit")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollHeight > document.documentElement.clientHeight")
            expect(page.locator("footer a")).to_be_visible()
            page.wait_for_function("document.documentElement.scrollWidth === document.documentElement.clientWidth")
            expect(daily.locator(".chart-hit")).to_have_count(14)
            for svg in (hourly, daily):
                # Unfitted charts draw at their box's real pixel size, so labels are never rescaled.
                assert svg.evaluate("""s => { const v = s.viewBox.baseVal, r = s.getBoundingClientRect();
                    return Math.abs(v.width - r.width) <= 1 && Math.abs(v.height - r.height) <= 1; }""")
            assert check_chart_marks(hourly, 72, fitted=False) == check_chart_marks(daily, 14, fitted=False)

        page.set_viewport_size({"width": 1280, "height": 600})
        expect(page.locator(".window-fit")).to_have_count(0)
        page.mouse.move(840, 400)
        for _ in range(2):
            page.mouse.wheel(0, 1000)
            page.wait_for_function("scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 1")
            scroll_before_update = page.evaluate("scrollY")
            page.locator("#updated").evaluate("""updated => {
                updated.textContent += " ";
                return new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            }""")
            assert page.evaluate("scrollY") == scroll_before_update

        scroll_before_resize = page.evaluate("scrollY")
        page.set_viewport_size({"width": 1280, "height": 580})
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        expect(page.locator(".window-fit")).to_have_count(0)
        assert page.evaluate("scrollY") == scroll_before_resize

        page.set_viewport_size({"width": 1280, "height": 720})
        expect(shell).to_have_class(FITTED)
        page.locator("footer").evaluate("""footer => {
            const note = document.createElement("div");
            note.id = "test-extra-attribution";
            note.textContent = "Additional attribution. ".repeat(1200);
            footer.append(note);
        }""")
        expect(page.locator(".window-fit")).to_have_count(0)
        expect(page.locator("footer a")).to_be_visible()
        page.locator("#test-extra-attribution").evaluate("note => note.remove()")
        expect(shell).to_have_class(FITTED)

        page.set_viewport_size({"width": 2560, "height": 1236})
        chrome_settings = browser.new_page()
        chrome_settings.goto("chrome://settings/appearance")
        for zoom in (125, 150):
            chrome_settings.locator("#zoomLevel").select_option(label=f"{zoom}%")
            page.wait_for_function("factor => Math.abs(devicePixelRatio - factor) < 0.002", arg=zoom / 100)
            page.wait_for_function("""() => {
                const page = document.documentElement;
                return document.querySelector(".window-fit") && page.scrollHeight === page.clientHeight &&
                    document.querySelector("footer").getBoundingClientRect().bottom <= visualViewport.height;
            }""")
        chrome_settings.locator("#zoomLevel").select_option(label="125%")
        page.bring_to_front()
        page.set_viewport_size({"width": 2013, "height": 1235})
        page.wait_for_function("() => devicePixelRatio === 1.25 && innerWidth === 1610 && innerHeight === 988")
        expect(shell).to_have_class(FITTED)
        # Model the affected tab's resolved CSS while preserving the values written by the fit pass.
        stale_consumers = page.add_style_tag(content="""
            #dashboard:has(.layout-profile-stack[style*="--fit-row-tracks:"],
                           .layout-profile-stack[style*="grid-template-rows:"])
                .layout-profile-stack .layout-profile-stack { grid-template-rows: 124px 782px; }
            #dashboard:has(.layout-profile-stack[style*="--fit-row-tracks:"],
                           .layout-profile-stack[style*="grid-template-rows:"])
                .chart:has(svg) { height: 136px; }
        """)
        page.locator("#updated").evaluate("""updated => {
            updated.textContent += " ";
            return new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        expect(shell).to_have_class(FITTED)
        assert page.evaluate("document.scrollingElement.scrollHeight") == 988
        inner_stack = page.locator(".layout-profile-stack").last
        assert inner_stack.evaluate("e => e.style.gridTemplateRows === getComputedStyle(e).gridTemplateRows")
        for chart in (hourly, daily):
            assert chart.evaluate("svg => svg.clientHeight > 136 && "
                                  "svg.clientHeight === parseInt(svg.parentElement.style.height, 10)")
        stale_consumers.evaluate("node => node.remove()")

        page.set_viewport_size({"width": 2013, "height": 750})
        expect(page.locator(".window-fit")).to_have_count(0)
        hourly_container = page.locator("#hours")
        inner_stack.evaluate("e => e.style.setProperty('grid-template-rows', 'none', 'important')")
        hourly_container.evaluate("e => e.style.setProperty('height', '136px', 'important')")
        page.set_viewport_size({"width": 2013, "height": 1235})
        expect(shell).to_have_class(FITTED)
        assert hourly_container.evaluate("e => e.clientHeight > 136")

        page.locator("#updated").evaluate("""updated => {
            const overflow = document.createElement("div");
            overflow.id = "test-out-of-flow-overflow";
            overflow.style.cssText = "position:absolute;top:1300px;width:1px;height:1px";
            document.body.append(overflow);
            updated.textContent += " ";
        }""")
        expect(page.locator(".window-fit")).to_have_count(0)
        assert page.evaluate("document.scrollingElement.scrollHeight") >= 1300
        assert inner_stack.evaluate("""e => [
            e.style.getPropertyValue("grid-template-rows"), e.style.getPropertyPriority("grid-template-rows")
        ]""") == ["none", "important"]
        assert hourly_container.evaluate("""e => [
            e.style.getPropertyValue("height"), e.style.getPropertyPriority("height")
        ]""") == ["136px", "important"]

        inner_stack.evaluate("e => e.style.removeProperty('grid-template-rows')")
        hourly_container.evaluate("e => e.style.removeProperty('height')")
        page.locator("#test-out-of-flow-overflow").evaluate("e => e.remove()")
        chrome_settings.locator("#zoomLevel").select_option(label="100%")
        chrome_settings.close()
        page.bring_to_front()

        select("")
        expect(selector).to_have_text("Using: default")
        expect(page.locator("#hours .hour")).to_have_count(24)
        expect(page.locator(".window-fit")).to_have_count(0)
        assert not errors
        browser.close()
