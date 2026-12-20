"""Dessine les images de l'installateur (art.html -> PNG, trois fois plus grandes pour les écrans très fins)."""
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    page = b.new_page(viewport={"width": 520, "height": 560}, device_scale_factor=3)
    page.goto((HERE / "art.html").as_uri())
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(300)
    for name in ("side", "net", "small"):
        page.locator("#" + name).screenshot(path=HERE / f"{name}.png", omit_background=True)
    b.close()
