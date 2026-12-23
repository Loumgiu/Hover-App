"""Miniatures de fenêtres via PrintWindow : fonctionne même si la fenêtre est cachée derrière une autre."""
import ctypes
import io
import time

import win32con
import win32gui
import win32ui
from PIL import Image

from . import winapi  # noqa: F401  (DPI awareness)

PW_RENDERFULLCONTENT = 2
TTL_OK, TTL_FAIL = 5.0, 30.0
WIDE = 1100   # grande miniature : la fenêtre mise en avant par les styles Immersion, Volets et Horizon
_cache: dict[tuple[int, int], tuple[float, bytes | None]] = {}


def _snapshot(hwnd: int, max_width: int) -> bytes | None:
    if not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
        return None
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    w, h = r - l, b - t
    if w <= 0 or h <= 0:
        return None
    hdc = win32gui.GetWindowDC(hwnd)
    mfc = win32ui.CreateDCFromHandle(hdc)
    save = mfc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(mfc, w, h)
        save.SelectObject(bmp)
        if not ctypes.windll.user32.PrintWindow(hwnd, save.GetSafeHdc(), PW_RENDERFULLCONTENT):
            return None
        img = Image.frombuffer("RGB", (w, h), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        save.DeleteDC()
        mfc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)
    if img.getextrema() == ((0, 0), (0, 0), (0, 0)):   # rendu noir : l'appli n'a pas répondu à PrintWindow
        return None
    if w > max_width:
        img = img.resize((max_width, max(1, round(h * max_width / w))), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=60)
    return buf.getvalue()


def thumbnail(hwnd: int, max_width: int = 560) -> bytes | None:
    """Miniature JPEG, ou None (fenêtre réduite, rendu impossible). Résultat mis en cache quelques secondes."""
    now = time.monotonic()
    hit = _cache.get((hwnd, max_width))
    if hit and now - hit[0] < (TTL_OK if hit[1] else TTL_FAIL):
        return hit[1]
    try:
        data = _snapshot(hwnd, max_width)
    except Exception:
        data = None
    _cache[hwnd, max_width] = (now, data)
    if len(_cache) > 200:   # évite une croissance sans fin
        for k in [k for k, v in _cache.items() if now - v[0] > TTL_FAIL]:
            _cache.pop(k, None)
    return data
