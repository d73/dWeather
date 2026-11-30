"""Build Windows tile background PNGs from editable SVG source artwork."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
source = root / "assets" / "tile-backgrounds"
output = root / "package" / "Assets" / "backgrounds"
source.mkdir(parents=True, exist_ok=True)
output.mkdir(parents=True, exist_ok=True)
clouds = ('<path d="M0 440c80-80 150-46 203-23 40-76 136-83 194-23 68-56 145-44 223 10v216H0z" '
          'fill="#e4f4ff" opacity=".20"/><path d="M0 504c95-50 181-28 251 6 62-50 141-56 211-22 '
          '45-22 99-16 158 8v124H0z" fill="#e4f4ff" opacity=".13"/>')
sun = ('<circle cx="497" cy="120" r="68" fill="#fff4c7" opacity=".30"/>'
       '<circle cx="497" cy="120" r="48" fill="#ffda70" opacity=".75"/>')
moon = '<path d="M500 45a71 71 0 1 0 85 101 68 68 0 0 1-85-101z" fill="#fff0c7" opacity=".8"/>'
rain = ('<path d="M100 365l-20 47m102-43-20 47m102-43-20 47m102-43-20 47m102-43-20 47m102-43-20 47" '
        'stroke="#b5e6ff" stroke-width="9" stroke-linecap="round" opacity=".38"/>')
snow = ('<g fill="#eef8ff" opacity=".45"><circle cx="93" cy="340" r="6"/><circle cx="197" cy="380" r="5"/>'
        '<circle cx="302" cy="340" r="7"/><circle cx="408" cy="380" r="5"/>'
        '<circle cx="518" cy="340" r="6"/></g>')
scenes = {
    "clear-day": ("#397fb5", "#173b61", sun + clouds),
    "clear-night": ("#172b52", "#080f21", moon + clouds),
    "cloudy": ("#59758b", "#20364d", clouds),
    "rain": ("#385d7c", "#13283f", clouds + rain),
    "snow": ("#7294ac", "#304b65", clouds + snow),
    "alert": ("#9a6725", "#392a22", clouds),
}
chrome = Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
    page = browser.new_page(viewport={"width": 620, "height": 620}, device_scale_factor=1)
    for name, (top, bottom, scenery) in scenes.items():
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 620 620" width="620" height="620">'
               f'<defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="{top}"/>'
               f'<stop offset="1" stop-color="{bottom}"/></linearGradient></defs>'
               f'<rect width="620" height="620" fill="url(#sky)"/>{scenery}</svg>')
        (source / f"{name}.svg").write_text(svg, encoding="utf-8")
        page.set_content(f"<style>html,body{{margin:0}}</style>{svg}")
        page.locator("svg").screenshot(path=str(output / f"{name}.png"))
    browser.close()
