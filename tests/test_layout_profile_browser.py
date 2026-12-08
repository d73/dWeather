"""Headless checks for profile selection, persistence, and dashboard reflow."""

import os
from copy import deepcopy
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from browser_helpers import chrome_path
from playwright.sync_api import expect, sync_playwright

from dweather.config import Config
from dweather.layout_profiles import read_profile
from dweather.models import City

PROJECT = Path(__file__).resolve().parents[1]


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Uses locally installed Chrome")
def test_profile_picker_and_responsive_layout():
    chrome = chrome_path()
    if chrome is None:
        pytest.skip("Chrome not installed")
    default = read_profile(PROJECT / "config" / "layouts" / "default.json")
    alternate = deepcopy(default)
    alternate["profile"] = "Expanded"
    alternate["datasets"]["hourly-24"]["count"] = 72
    alternate["datasets"]["daily-10"]["count"] = 14
    outlook = alternate["display"]["columns"][1]["rows"][2]
    outlook.pop("breakpoints")
    outlook["title"] = "Outlook Summary"
    outlook["columns"].reverse()
    outlook["columns"][1]["fields"].remove("low")
    city = City("Example City", 10, 20)
    config = {**asdict(Config(home_city=city.id)), "cities": [{**asdict(city), "id": city.id}],
              "api_key_set": False, "api_key_status": "missing"}
    hours = [{"time": f"{hour:02d}:00:00", "temperature": 60, "precipitation_probability": 15}
             for hour in range(24)]
    days = [{"date": str(date.today() + timedelta(days=day)), "high": 70, "low": 50,
             "precipitation_probability": 15, "hours": hours} for day in range(14)]
    weather = {"weather": {"days": days, "current": {"temperature": 60}, "alerts": [], "timezone": "UTC"},
               "updated_at": 0, "stale": False}
    chart_daily = deepcopy(default)
    chart_daily["profile"] = "Daily as chart"
    chart_daily["display"]["columns"][1]["rows"][2]["columns"][0]["presentation"] = "chart"
    hourly_bars = deepcopy(default)
    hourly_bars["profile"] = "Hourly bars and daily cards"
    rows = hourly_bars["display"]["columns"][1]["rows"]
    rows[1]["presentation"] = "horizontal-bars"
    rows[2]["columns"][0]["presentation"] = "cards"
    new_panel = rows[2]["columns"][1]
    new_panel.update(id="hourly-chart", dataset="hourly-24", fields=["time", "temperature"])
    reordered = deepcopy(default)
    reordered["profile"] = "Sidebar in the middle"
    city_column, dashboard_column = reordered["display"]["columns"]
    top, hourly, outlook = dashboard_column["rows"]
    daily, chart, sun_sky = outlook["columns"]
    outlook["columns"] = [{"rows": [daily, chart]}, sun_sky]
    outlook.pop("breakpoints")
    reordered["display"]["columns"] = [{"rows": [top, hourly]}, city_column, outlook]
    options = {"profiles": [alternate, default]}

    def serve(route):
        path = urlsplit(route.request.url).path
        web = PROJECT / "dweather" / "web"
        if path == "/":
            route.fulfill(path=web / "index.html")
        elif path.startswith("/static/") and (file := web / Path(path).name).is_file():
            route.fulfill(path=file, content_type="text/css" if file.suffix == ".css" else "text/javascript")
        elif path == "/api/bootstrap":
            route.fulfill(json={"token": "test", "config": config, "weather": weather,
                                "layout_profiles": options["profiles"], "dismissals": {"notices": [], "alerts": {}}})
        elif path == "/api/config":
            route.fulfill(json=config)
        elif path == "/api/background-status":
            route.fulfill(json={"error": None})
        else:
            route.fulfill(status=404)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        second = browser.new_page(viewport={"width": 1400, "height": 900})
        for tab in [page, second]:
            tab.route("https://dweather.test/**", serve)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("https://dweather.test/")
        expect(page.locator("#layout-profile-status")).to_have_text("Using: default")
        assert not errors and not page.locator("#notice").text_content(), (errors, page.locator("#notice").inner_text())
        expect(page.locator("#hours .hour")).to_have_count(24)
        expect(page.locator("#days .day")).to_have_count(10)
        expect(page.get_by_role("separator", name="Resize chart width")).to_be_visible()

        def open_settings():
            page.get_by_role("button", name="Settings").click()
            return page.get_by_label("Layout", exact=True)

        picker = open_settings()
        expect(page.locator("svg.layout-profile-icon title").first).to_have_text(
            "Layout profiles load from config/layouts/ and config/layouts/personal/"
        )
        status = page.locator("#layout-profile-status")
        expect(picker.locator("option")).to_have_text(["Automatic", "Expanded", "default"])
        expect(status).to_have_text("Using: default")
        page.bring_to_front()
        page.locator('#settings-pane-appearance input[name="weather_background"]:checked').focus()
        page.keyboard.press("Tab")
        expect(picker).to_be_focused()
        assert picker.evaluate("e => getComputedStyle(e).outlineWidth") == "2px"
        picker.press("ArrowDown")
        picker.press("Enter")
        expect(picker).to_have_value("Expanded")
        expect(status).to_be_hidden()
        expect(page.locator("#hours .hour")).to_have_count(72)
        expect(page.locator("#days .day")).to_have_count(14)
        expect(page.locator("#chart .chart-hit")).to_have_count(14)
        expect(page.locator("#chart polyline:not(.chart-line-precipitation_probability)")).to_have_count(1)
        expect(page.locator("#chart .chart-line-precipitation_probability")).to_have_count(1)
        group = page.get_by_role("region", name="Outlook Summary")
        expect(group.get_by_role("heading", name="Outlook Summary")).to_be_attached()
        expect(group.locator("#chart")).to_be_attached()

        page.reload()
        expect(page.locator("#hours .hour")).to_have_count(72)
        second.goto("https://dweather.test/")
        expect(second.locator("#hours .hour")).to_have_count(24)
        for width, tracks in [(901, 3), (900, 2), (651, 2), (650, 1)]:
            page.set_viewport_size({"width": width, "height": 900})
            row = page.locator(".layout-profile-row").last
            expect(row.locator("[data-layout-panel]").first).to_have_attribute("data-layout-panel", "sun-sky")
            page.wait_for_function(
                "n => getComputedStyle(document.querySelector('.layout-profile-row:last-child'))"
                ".gridTemplateColumns.split(' ').length === n", arg=tracks,
            )

        picker = open_settings()
        picker.select_option("")
        expect(status).to_have_text("Using: default")
        assert page.evaluate("localStorage.getItem('dweather-layout-profile')") is None
        page.get_by_role("button", name="Close settings").click()
        for width, tracks in [(901, 3), (900, 2), (651, 2), (650, 1)]:
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function(
                "n => getComputedStyle(document.querySelector('.bottom')).gridTemplateColumns.split(' ').length === n",
                arg=tracks,
            )
        page.evaluate("localStorage.setItem('dweather-layout-profile', 'removed')")
        page.reload()
        picker = open_settings()
        expect(picker).to_have_value("")
        expect(status).to_have_text("Using: default")
        options["profiles"] = [alternate, {**default, "profile": "Default"}]
        page.reload()
        picker = open_settings()
        expect(status).to_have_text("Using: Expanded")
        expect(picker).to_have_value("")
        options["profiles"] = [default, chart_daily, hourly_bars, reordered]
        page.reload()
        picker = open_settings()
        daily = page.locator('[data-layout-panel="daily-forecast"]')
        hourly = page.locator('[data-layout-panel="hourly-forecast"]')
        expect(daily.locator(".day .range-bar")).to_have_count(10)
        expect(hourly.locator(".hour")).to_have_count(24)
        picker.select_option("Daily as chart")
        expect(daily.locator(".chart-hit")).to_have_count(10)
        expect(daily.locator(".day")).to_have_count(0)
        expect(hourly.locator(".hour")).to_have_count(24)
        picker.select_option("Hourly bars and daily cards")
        expect(hourly.locator(".day .range-bar")).to_have_count(24)
        expect(daily.locator(".hour")).to_have_count(10)
        hourly_chart = page.locator('[data-layout-panel="hourly-chart"]')
        expect(hourly_chart.locator(".chart-hit")).to_have_count(24)
        expect(hourly_chart.locator("polyline")).to_have_count(1)
        picker.select_option("")
        expect(daily.locator(".day .range-bar")).to_have_count(10)
        expect(hourly.locator(".hour")).to_have_count(24)
        expect(hourly_chart).to_have_count(0)

        picker.select_option("Sidebar in the middle")
        page.get_by_role("button", name="Close settings").click()
        sidebar = page.locator("#city-sidebar")
        overview = page.locator('[data-layout-group="outlook"]')
        page.set_viewport_size({"width": 1400, "height": 900})
        assert hourly.bounding_box()["x"] < sidebar.bounding_box()["x"] < overview.bounding_box()["x"]
        chart = overview.locator('[data-layout-panel="temperature-precipitation"]')
        sky = overview.locator('[data-layout-panel="sun-sky"]')
        assert daily.bounding_box()["y"] < chart.bounding_box()["y"]
        assert chart.bounding_box()["x"] < sky.bounding_box()["x"]
        page.set_viewport_size({"width": 650, "height": 900})
        page.wait_for_function(
            "() => getComputedStyle(document.querySelector('[data-layout-group=outlook] > .layout-profile-row'))"
            ".gridTemplateColumns.split(' ').length === 1",
        )
        assert sidebar.bounding_box()["y"] < hourly.bounding_box()["y"] < overview.bounding_box()["y"]
        assert chart.bounding_box()["y"] < sky.bounding_box()["y"]
        picker = open_settings()
        picker.select_option("")

        options["profiles"] = []
        page.reload()
        picker = open_settings()
        expect(picker).to_be_disabled()
        expect(status).to_have_text("No usable profiles · using built-in")
        expect(page.locator("#layout-profile-info")).to_be_visible()
        expect(page.locator("#layout-profile-info title")).to_have_text(
            "Add a valid JSONC profile to config/layouts/personal/ to enable switching"
        )
        expect(page.locator("#hours .hour")).to_have_count(24)
        browser.close()
