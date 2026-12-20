"""Rotation de l'écran du PC (portrait) pour les fenêtres qui refusent de devenir assez étroites (ex. Claude Desktop).
Le changement est TEMPORAIRE (jamais écrit dans le registre : un redémarrage remet tout d'aplomb) et l'orientation d'origine est
gardée dans un fichier : au prochain démarrage du serveur, l'écran est remis comme avant si la connexion a coupé en pleine rotation.
Raccourci d'urgence sur le PC : Ctrl+Alt+Maj+R."""
import ctypes
import json
import threading
import time
from ctypes import wintypes
from pathlib import Path

import win32api
import win32con

STATE_FILE = Path(__file__).resolve().parent.parent / ".rotation.json"
DMDO_DEFAULT, DMDO_90, DMDO_180, DMDO_270 = 0, 1, 2, 3
_lock = threading.Lock()


def _mode(device: str):
    return win32api.EnumDisplaySettings(device, win32con.ENUM_CURRENT_SETTINGS)


def device_of_window(hwnd: int) -> str:
    return win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST))["Device"]


def _apply(device: str, orientation: int) -> bool:
    """Passe l'écran `device` à l'orientation voulue (largeur et hauteur échangées si on passe du paysage au portrait)."""
    dm = _mode(device)
    if dm.DisplayOrientation == orientation:
        return True
    quarter = lambda o: o in (DMDO_90, DMDO_270)
    if quarter(dm.DisplayOrientation) != quarter(orientation):
        dm.PelsWidth, dm.PelsHeight = dm.PelsHeight, dm.PelsWidth
    dm.DisplayOrientation = orientation
    dm.Fields = dm.Fields | win32con.DM_DISPLAYORIENTATION | win32con.DM_PELSWIDTH | win32con.DM_PELSHEIGHT
    ok = win32api.ChangeDisplaySettingsEx(device, dm, 0) == win32con.DISP_CHANGE_SUCCESSFUL   # flags 0 : temporaire
    time.sleep(1.5)   # Windows réorganise les fenêtres
    return ok


def is_rotated() -> bool:
    return STATE_FILE.exists()


def rotate_portrait(hwnd: int) -> bool:
    """Met l'écran qui porte la fenêtre en portrait. False si Windows ou le pilote refuse."""
    with _lock:
        if is_rotated():
            return True
        device = device_of_window(hwnd)
        original = _mode(device).DisplayOrientation
        if original in (DMDO_90, DMDO_270):
            return True   # déjà en portrait : rien à faire, rien à remettre
        STATE_FILE.write_text(json.dumps({"device": device, "orientation": original}), encoding="utf-8")   # AVANT de toucher à l'écran
        if _apply(device, DMDO_270):
            _refresh_capture()
            return True
        STATE_FILE.unlink(missing_ok=True)
        return False


def restore() -> bool:
    """Remet l'écran dans son orientation d'origine. True si l'écran est (ou était déjà) comme avant."""
    with _lock:
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        ok = _apply(state["device"], int(state["orientation"]))
        if ok:
            STATE_FILE.unlink(missing_ok=True)
            _refresh_capture()
        return ok


def _refresh_capture() -> None:
    from . import capture
    capture.refresh()


def start_emergency_hotkey() -> None:
    """Ctrl+Alt+Maj+R sur le PC : remet l'écran à l'horizontale, quoi qu'il arrive."""
    def loop():
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x0004, ord("R")):   # Alt | Ctrl | Maj
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:   # WM_HOTKEY
                restore()
    threading.Thread(target=loop, daemon=True, name="hotkey-ecran").start()
