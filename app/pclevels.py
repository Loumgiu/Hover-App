"""Volume et luminosité du PC, réglables depuis le téléphone.
La luminosité passe par le câble de l'écran (DDC/CI) pour un écran externe, ou par Windows (WMI) pour un écran de portable.
Un écran qui n'accepte ni l'un ni l'autre renvoie None : le téléphone le dit au lieu de montrer un curseur mort."""
import ctypes
import logging
from ctypes import wintypes

from . import audio

log = logging.getLogger("uvicorn.error")


class _PhysicalMonitor(ctypes.Structure):
    _fields_ = [("handle", wintypes.HANDLE), ("description", wintypes.WCHAR * 128)]


def _physical_monitors() -> list:
    user32, dxva2 = ctypes.windll.user32, ctypes.windll.dxva2
    found: list = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hmon, _hdc, _rect, _data):
        n = wintypes.DWORD()
        if dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(wintypes.HMONITOR(hmon), ctypes.byref(n)) and n.value:
            arr = (_PhysicalMonitor * n.value)()
            if dxva2.GetPhysicalMonitorsFromHMONITOR(wintypes.HMONITOR(hmon), n.value, arr):
                found.extend(wintypes.HANDLE(m.handle) for m in arr)
        return True

    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return found


def _ddc(value: int | None) -> int | None:
    """Lit (value=None) ou règle la luminosité des écrans externes. Renvoie le pourcentage du premier écran qui répond."""
    dxva2 = ctypes.windll.dxva2
    result = None
    for handle in _physical_monitors():
        try:
            lo, cur, hi = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            if not dxva2.GetMonitorBrightness(handle, ctypes.byref(lo), ctypes.byref(cur), ctypes.byref(hi)) or hi.value <= lo.value:
                continue
            if value is not None:
                if not dxva2.SetMonitorBrightness(handle, lo.value + round((hi.value - lo.value) * value / 100)):
                    continue
                percent = value
            else:
                percent = round((cur.value - lo.value) * 100 / (hi.value - lo.value))
            result = percent if result is None else result
        finally:
            dxva2.DestroyPhysicalMonitor(handle)
    return result


def _wmi(value: int | None) -> int | None:
    """Écran intégré d'un portable."""
    import comtypes
    import win32com.client
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    try:
        service = win32com.client.GetObject("winmgmts:root\\wmi")
        if value is None:
            for item in service.ExecQuery("SELECT CurrentBrightness FROM WmiMonitorBrightness"):
                return int(item.CurrentBrightness)
            return None
        for item in service.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"):
            item.WmiSetBrightness(1, value)
            return value
        return None
    except Exception:
        return None


def brightness(value: int | None = None) -> int | None:
    try:
        found = _ddc(value)
    except Exception:
        log.info("[luminosité] DDC/CI indisponible", exc_info=True)
        found = None
    return found if found is not None else _wmi(value)


def volume(value: int | None = None, muted: bool | None = None) -> tuple[int | None, bool]:
    """(volume en %, son coupé). Pendant que le téléphone écoute, Hover coupe le son du PC : il n'est alors pas modifié ici."""
    try:
        vol = audio._volume()
        if value is not None:
            vol.SetMasterVolumeLevelScalar(value / 100, None)
        if muted is not None and not audio.STATE_FILE.exists():
            vol.SetMute(1 if muted else 0, None)
        return round(vol.GetMasterVolumeLevelScalar() * 100), bool(vol.GetMute())
    except Exception:
        log.info("[volume] indisponible", exc_info=True)
        return None, False


def read() -> dict:
    percent, muted = volume()
    return {"volume": percent, "muted": muted, "listening": audio.STATE_FILE.exists(), "brightness": brightness()}


def apply(changes: dict) -> dict:
    def level(v):
        return min(100, max(0, int(v)))
    if "volume" in changes or "muted" in changes:
        volume(level(changes["volume"]) if "volume" in changes else None, bool(changes["muted"]) if "muted" in changes else None)
    if "brightness" in changes:
        brightness(level(changes["brightness"]))
    return read()
