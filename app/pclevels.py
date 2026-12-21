"""Volume et luminosité du PC, réglables depuis le téléphone.
La luminosité passe par le câble de l'écran (DDC/CI) pour un écran externe, ou par Windows (WMI) pour un écran de portable.
Un écran qui n'accepte ni l'un ni l'autre renvoie None : le téléphone le dit au lieu de montrer un curseur mort."""
import ctypes
import logging
import os
import threading
import time
from ctypes import wintypes

from . import audio, catalog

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


# Un écran externe répond mal pendant une à quelques secondes après un réglage : on insiste, et on se souvient de la dernière valeur.
RETRIES, PAUSE = 6, 0.3
_lock = threading.Lock()
_ranges: dict[int, tuple[int, int]] = {}   # rang de l'écran -> (mini, maxi) annoncés
_known: int | None = None                  # dernière luminosité lue ou réglée sur un écran externe


def _ddc(value: int | None) -> int | None:
    """Lit (value=None) ou règle la luminosité des écrans externes. Renvoie le pourcentage du premier écran qui répond."""
    dxva2 = ctypes.windll.dxva2
    result = None
    for index, handle in enumerate(_physical_monitors()):
        try:
            if value is None or index not in _ranges:
                lo, cur, hi = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
                if dxva2.GetMonitorBrightness(handle, ctypes.byref(lo), ctypes.byref(cur), ctypes.byref(hi)) and hi.value > lo.value:
                    _ranges[index] = (lo.value, hi.value)
                    if value is None and result is None:
                        result = round((cur.value - lo.value) * 100 / (hi.value - lo.value))
            if value is not None and index in _ranges:   # l'écriture ne dépend pas d'une lecture réussie juste avant
                lo_, hi_ = _ranges[index]
                if dxva2.SetMonitorBrightness(handle, lo_ + round((hi_ - lo_) * value / 100)) and result is None:
                    result = value
        finally:
            dxva2.DestroyPhysicalMonitor(handle)
    return result


def _wmi(value: int | None) -> int | None:
    """Écran intégré d'un portable : Windows règle lui-même le rétroéclairage."""
    import comtypes
    import win32com.client
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    try:
        service = win32com.client.GetObject("winmgmts:root\\wmi")
        if value is None:
            for item in service.ExecQuery("SELECT CurrentBrightness FROM WmiMonitorBrightness WHERE Active=TRUE"):
                return int(item.CurrentBrightness)
            return None
        done = None
        for item in service.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods WHERE Active=TRUE"):
            params = item.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
            params.Timeout, params.Brightness = 0, value
            item.ExecMethod_("WmiSetBrightness", params)
            done = value
        return done
    except Exception as e:
        log.info("[luminosité] réglage de l'écran intégré impossible (%s)", e)   # normal sur un PC fixe : pas d'écran intégré
        return None


def brightness(value: int | None = None) -> int | None:
    """Écran intégré (portable) et écrans externes : un réglage s'applique à tous ceux qui l'acceptent."""
    global _known
    with _lock:   # deux réglages en même temps sur le même câble se font échouer
        inner = _wmi(value)
        # on n'insiste que sur un écran externe qui a déjà répondu : sinon chaque mouvement du curseur attendrait pour rien
        tries = RETRIES if value is not None and _known is not None else 1 if _known is not None or inner is not None else 3
        outer = None
        for attempt in range(tries):
            try:
                outer = _ddc(value)
            except Exception:
                log.info("[luminosité] DDC/CI indisponible", exc_info=True)
            if outer is not None:
                _known = outer
                break
            if attempt + 1 < tries:
                time.sleep(PAUSE)
        if inner is not None:
            return inner
        if outer is None and _known is not None and value is not None:
            log.info("[luminosité] l'écran n'a pas pris le réglage %d %%", value)
        return outer if outer is not None else _known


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


def _sessions() -> list:
    """Les programmes qui ont une ligne dans le mélangeur de Windows : (identifiant, réglage de volume)."""
    import comtypes
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    from pycaw.pycaw import AudioUtilities
    found = []
    for s in AudioUtilities.GetAllSessions():
        try:
            if s.ProcessId == os.getpid():
                continue
            name, exe = (s.Process.name(), None) if s.Process else ("system", None)
            if s.Process:
                try:
                    exe = s.Process.exe()
                except Exception:
                    pass   # programme protégé : on garde son initiale
            found.append((name, s.SimpleAudioVolume, exe))
        except Exception:
            continue   # programme qui vient de se fermer
    return found


def _app_name(key: str) -> str:
    if key == "system":
        return "Sons du système"
    name = key[:-4] if key.lower().endswith(".exe") else key
    return name[:1].upper() + name[1:]


def _icon(key: str, exe: str | None) -> str | None:
    """Clé du logo officiel du programme (le même que sur l'accueil)."""
    if not exe:
        return None
    try:
        return catalog.window_icon_key({"exe": exe, "process": key[:-4] if key.lower().endswith(".exe") else key, "title": ""}, catalog.apps())
    except Exception:
        return None


def mixer(app: str | None = None, value: int | None = None, muted: bool | None = None) -> list[dict]:
    """Volume de chaque programme. Un même programme peut avoir plusieurs sessions : elles sont réglées ensemble, une seule ligne."""
    rows: dict[str, dict] = {}
    try:
        for key, vol, exe in _sessions():
            if key == app:
                if value is not None:
                    vol.SetMasterVolume(value / 100, None)
                if muted is not None:
                    vol.SetMute(1 if muted else 0, None)
            rows.setdefault(key, {"id": key, "name": _app_name(key), "volume": round(vol.GetMasterVolume() * 100), "muted": bool(vol.GetMute()), "icon": _icon(key, exe)})
    except Exception:
        log.info("[mélangeur] indisponible", exc_info=True)
    return sorted(rows.values(), key=lambda r: (r["id"] == "system", r["name"].lower()))


def read() -> dict:
    percent, muted = volume()
    return {"volume": percent, "muted": muted, "listening": audio.STATE_FILE.exists(), "brightness": brightness(), "apps": mixer()}


def apply(changes: dict) -> dict:
    def level(v):
        return min(100, max(0, int(v)))
    if "volume" in changes or "muted" in changes:
        volume(level(changes["volume"]) if "volume" in changes else None, bool(changes["muted"]) if "muted" in changes else None)
    if "app" in changes:
        mixer(str(changes["app"]), level(changes["app_volume"]) if "app_volume" in changes else None,
              bool(changes["app_muted"]) if "app_muted" in changes else None)
    if "brightness" in changes:
        brightness(level(changes["brightness"]))
    return read()
