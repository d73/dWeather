"""Create the prototype's vector weather symbols and Windows-compatible PNG assets."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
vectors = root / "assets" / "weather"
rasters = root / "package" / "Assets" / "weather"
compact = root / "package" / "Assets" / "weather-compact"
vectors.mkdir(parents=True, exist_ok=True)
rasters.mkdir(parents=True, exist_ok=True)
compact.mkdir(parents=True, exist_ok=True)
sun = '<circle cx="22" cy="20" r="10" fill="#ffda70"/><path d="M22 3v5M22 32v5M5 20h5M34 20h5M10 8l4 4M30 28l4 4M34 8l-4 4M14 28l-4 4" stroke="#ffda70" stroke-width="3"/>'  # noqa: E501
moon = '<path d="M30 7a15 15 0 1 0 14 22A14 14 0 0 1 30 7Z" fill="#ffe7a1"/>'
cloud = '<path d="M16 46a10 10 0 0 1 0-20 15 15 0 0 1 29 3 9 9 0 0 1-1 17Z" fill="#f3f7fb" stroke="#d4e3ef" stroke-width="2"/>'  # noqa: E501
rain = '<path d="M21 51l-3 6m14-6-3 6m14-6-3 6" stroke="#83d7ff" stroke-width="4" stroke-linecap="round"/>'
snow = '<path d="M20 50v9m-4-7 8 5m-8 0 8-5m12-2v9m-4-7 8 5m-8 0 8-5" stroke="#b7e8ff" stroke-width="2"/>'
fog = '<path d="M12 48h40M16 54h32M20 60h24" stroke="#dbeaf5" stroke-width="3" stroke-linecap="round"/>'
wind = '<path d="M8 25h33c10 0 10-13 1-13-5 0-7 3-7 6M8 34h43c8 0 8 12 0 12-4 0-6-2-6-5M8 43h23" fill="none" stroke="#dbeaf5" stroke-width="4" stroke-linecap="round"/>'  # noqa: E501
bolt = '<path d="M34 43l-7 11h6l-3 8 12-14h-7l3-5Z" fill="#ffda70"/>'
art = {
    "clear-day": sun,
    "clear-night": moon,
    "partly-cloudy-day": sun + cloud,
    "partly-cloudy-night": moon + cloud,
    "cloudy": cloud,
    "rain": cloud + rain,
    "snow": cloud + snow,
    "sleet": cloud + rain + snow,
    "wind": wind,
    "fog": cloud + fog,
    "thunder-rain": cloud + rain + bolt,
    "unknown": cloud,
}
chrome = Path(os.environ["PROGRAMFILES"]) / "Google/Chrome/Application/chrome.exe"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
    page = browser.new_page(viewport={"width": 64, "height": 64}, device_scale_factor=2)
    small_page = browser.new_page(viewport={"width": 24, "height": 24}, device_scale_factor=1)
    for name, content in art.items():
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">{content}</svg>'
        (vectors / f"{name}.svg").write_text(svg, encoding="utf-8")
        page.set_content(f"<style>html,body{{margin:0;background:transparent}}</style>{svg}")
        page.locator("svg").screenshot(path=str(rasters / f"{name}.png"), omit_background=True)
        small_svg = svg.replace('width="64" height="64"', 'width="24" height="24"')
        small_page.set_content(f"<style>html,body{{margin:0;background:transparent}}</style>{small_svg}")
        small_page.locator("svg").screenshot(path=str(compact / f"{name}.png"), omit_background=True)
    browser.close()

