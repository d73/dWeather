"""Generate packaged raster range bars from scalable vector source."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
source = root / "assets" / "tile-ranges"
output = root / "package" / "Assets" / "ranges"
source.mkdir(parents=True, exist_ok=True)
output.mkdir(parents=True, exist_ok=True)
chrome = Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, executable_path=str(chrome))
    page = browser.new_page(viewport={"width": 120, "height": 16}, device_scale_factor=2)
    for start in range(6):
        for end in range(start + 1, 7):
            name = f"range-{start}-{end}"
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 16" width="120" height="16">'
                '<rect x="1" y="5" width="118" height="6" rx="3" fill="#b8d9ed" opacity=".25"/>'
                f'<rect x="{1 + start * 118 / 6:.2f}" y="5" width="{(end - start) * 118 / 6:.2f}" '
                'height="6" rx="3" fill="#a7e1fb"/></svg>'
            )
            (source / f"{name}.svg").write_text(svg, encoding="utf-8")
            page.set_content(f"<style>html,body{{margin:0;background:transparent}}</style>{svg}")
            page.locator("svg").screenshot(path=str(output / f"{name}.png"), omit_background=True)
    browser.close()
