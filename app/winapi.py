"""Fenêtres Windows : liste, focus, rectangle réel."""
import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass

import win32con
import win32gui
import win32process

# Coordonnées en pixels physiques (sinon décalage avec la capture sur écran mis à l'échelle)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:  # déjà défini ou indisponible
    pass

_user32 = ctypes.windll.user32
_dwm = ctypes.windll.dwmapi
_kernel32 = ctypes.windll.kernel32
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int


def _cloaked(hwnd: int) -> bool:
    val = wintypes.DWORD(0)
    _dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return bool(val.value)


def _process_path(hwnd: int) -> str:
    """Chemin complet de l'exécutable qui possède la fenêtre (vide si inaccessible)."""
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
        finally:
            _kernel32.CloseHandle(h)
    except Exception:
        pass
    return ""


def app_user_model_id(hwnd: int) -> str:
    """Identifiant d'application (AUMID) déclaré par la fenêtre : relie une fenêtre du Store à son application."""
    try:
        from win32com.propsys import propsys, pscon
        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        return str(store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() or "")
    except Exception:
        return ""


def _is_app_window(hwnd: int) -> bool:
    if not win32gui.IsWindowVisible(hwnd) or _cloaked(hwnd):
        return False
    if not win32gui.GetWindowText(hwnd).strip():
        return False
    ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if ex & win32con.WS_EX_TOOLWINDOW and not ex & win32con.WS_EX_APPWINDOW:
        return False
    if win32gui.GetWindow(hwnd, win32con.GW_OWNER) and not ex & win32con.WS_EX_APPWINDOW:
        return False
    return True


def list_windows() -> list[dict]:
    result: list[dict] = []

    def cb(hwnd, _):
        if _is_app_window(hwnd):
            exe = _process_path(hwnd)
            result.append({
                "hwnd": hwnd,
                "title": win32gui.GetWindowText(hwnd),
                "process": os.path.splitext(os.path.basename(exe))[0],
                "exe": exe,
                "aumid": app_user_model_id(hwnd),
                "minimized": bool(win32gui.IsIconic(hwnd)),
            })
        return True

    win32gui.EnumWindows(cb, None)
    return result


def window_exists(hwnd: int) -> bool:
    return bool(win32gui.IsWindow(hwnd)) and win32gui.IsWindowVisible(hwnd) != 0


def get_rect(hwnd: int) -> Rect | None:
    """Rectangle visible de la fenêtre (sans les bordures invisibles de Windows 10/11)."""
    if not window_exists(hwnd) or win32gui.IsIconic(hwnd):
        return None
    r = wintypes.RECT()
    ok = _dwm.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r))
    if ok != 0:
        l, t, rr, b = win32gui.GetWindowRect(hwnd)
        r.left, r.top, r.right, r.bottom = l, t, rr, b
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return None
    return Rect(r.left, r.top, w, h)


def focus_window(hwnd: int) -> bool:
    """Restaure et met la fenêtre au premier plan. Renvoie True si elle l'est ensuite."""
    if not window_exists(hwnd):
        return False
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # Windows refuse SetForegroundWindow à un processus en arrière-plan tant qu'il n'a pas reçu d'entrée : on simule une touche
    # sans effet (VK_NONAME). Alt, utilisé avant, ouvrait la barre de menus de Claude, Bloc-notes, etc.
    _user32.keybd_event(0xFC, 0, 0, 0)
    _user32.keybd_event(0xFC, 0, 2, 0)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass
    for _ in range(10):
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.05)
    return win32gui.GetForegroundWindow() == hwnd


def _is_topmost(hwnd: int) -> bool:
    return bool(win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST)


def set_order(hwnds: list[int]) -> None:
    """Empile les fenêtres dans cet ordre, la première devant. Les réduites, celles qui ne répondent plus et les « toujours visibles »
    sont laissées où elles sont (une fenêtre placée derrière une « toujours visible » le deviendrait aussi)."""
    order = [h for h in dict.fromkeys(hwnds)
             if window_exists(h) and not win32gui.IsIconic(h) and not _is_topmost(h) and not _user32.IsHungAppWindow(h)]
    if not order:
        return
    now = [w["hwnd"] for w in list_windows() if w["hwnd"] in order]
    if not now or now[0] != order[0]:
        focus_window(order[0])
    flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE | win32con.SWP_NOOWNERZORDER
    above = order[0]
    for h in order[1:]:
        try:
            win32gui.SetWindowPos(h, above, 0, 0, 0, 0, flags)
            above = h
        except win32gui.error:
            continue   # fenêtre fermée entre-temps, ou programme lancé en administrateur : Windows refuse


def cursor_pos() -> tuple[int, int]:
    return win32gui.GetCursorPos()


def is_foreground(hwnd: int) -> bool:
    return win32gui.GetForegroundWindow() == hwnd


# ---- Adapter une fenêtre à la forme du téléphone ----
_saved_places: dict[int, tuple] = {}   # hwnd -> position d'origine (GetWindowPlacement), pour la remettre comme avant
MIN_FIT_WIDTH = 380


def work_area(hwnd: int) -> tuple[int, int, int, int]:
    """Zone utile (sans barre des tâches) de l'écran où se trouve la fenêtre : gauche, haut, largeur, hauteur."""
    import win32api
    info = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST))
    l, t, r, b = info["Work"]
    return l, t, r - l, b - t


def fit_size(aspect: float, area_w: int, area_h: int) -> tuple[int, int]:
    """Taille (largeur, hauteur) d'une fenêtre de proportions du téléphone (largeur/hauteur = aspect) tenant dans la zone utile."""
    aspect = min(max(aspect, 0.3), 2.4)   # du portrait étroit au paysage allongé (téléphone couché)
    h = int(area_h * 0.94)
    w = int(h * aspect)
    if w < MIN_FIT_WIDTH:   # trop étroite : beaucoup d'applications se déforment, on élargit
        w = MIN_FIT_WIDTH
    if w > area_w * 0.96:
        w = int(area_w * 0.96)
        h = int(w / aspect)
    return w, min(h, area_h)


def is_fitted(hwnd: int) -> bool:
    return hwnd in _saved_places


_modes: dict[int, str] = {}   # hwnd -> dernier format choisi (« fit », « screen », « desktop », « phone »)
DESKTOP_SIZE = (1920, 1080)
SIZE_MODES = ("phone", "fit", "screen", "desktop")


def window_size(mode: str, aspect: float, area_w: int, area_h: int) -> tuple[int, int]:
    """Taille de la fenêtre pour un format : « fit » prend la forme du téléphone (avec une marge), « phone » la même sans marge, « screen » toute la zone utile,
    « desktop » un ordinateur classique 1920x1080 (réduit en gardant 16:9 si la zone est plus petite)."""
    if mode == "screen":
        return area_w, area_h
    if mode == "phone":   # l'écran du PC est déjà en portrait : la fenêtre a la forme de la zone d'affichage et en prend le maximum
        aspect = min(max(aspect, 0.3), 2.4)
        w, h = area_w, int(area_w / aspect)
        if h > area_h:
            w, h = int(area_h * aspect), area_h
        return w, h
    if mode == "desktop":
        w, h = DESKTOP_SIZE
        k = min(1.0, area_w / w, area_h / h)
        return int(w * k), int(h * k)
    return fit_size(aspect, area_w, area_h)


def size_window(hwnd: int, mode: str, aspect: float = 0.5) -> bool:
    """Met la fenêtre au format demandé (mémorise l'ancienne position la première fois). False si impossible."""
    if mode not in SIZE_MODES or not window_exists(hwnd):
        return False
    for old_hwnd in [h for h in _saved_places if not window_exists(h)]:
        del _saved_places[old_hwnd]   # fenêtres fermées depuis
        _modes.pop(old_hwnd, None)
    if hwnd not in _saved_places:
        _saved_places[hwnd] = win32gui.GetWindowPlacement(hwnd)
    if win32gui.IsIconic(hwnd) or win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    left, top, aw, ah = work_area(hwnd)
    w, h = window_size(mode, aspect, aw, ah)
    x, y = left + max(0, (aw - w) // 2), top + max(0, (ah - h) // 2)
    win32gui.SetWindowPos(hwnd, 0, x, y, w, h, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
    _modes[hwnd] = mode
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    print(f"[taille] {mode} aspect={aspect:.2f} zone={aw}x{ah} demandé={w}x{h} obtenu={r - l}x{b - t}", flush=True)   # une appli qui refuse de rétrécir se voit ici
    return True


def fit_window(hwnd: int, aspect: float) -> bool:
    """Redimensionne la fenêtre à la forme du téléphone (mémorise l'ancienne position). False si impossible."""
    return size_window(hwnd, "fit", aspect)


def size_mode(hwnd: int) -> str | None:
    return _modes.get(hwnd) if hwnd in _saved_places else None


def restore_window(hwnd: int) -> bool:
    """Remet la fenêtre comme elle était avant « Adapter » (taille, position, agrandie ou non)."""
    place = _saved_places.pop(hwnd, None)
    _modes.pop(hwnd, None)
    if place is None or not window_exists(hwnd):
        return False
    if win32gui.IsIconic(hwnd):   # réduite par l'utilisateur : elle reste réduite, mais retrouvera sa taille d'origine en revenant
        flags, show, pmin, pmax, normal = place
        if show == win32con.SW_SHOWMAXIMIZED:
            flags |= win32con.WPF_RESTORETOMAXIMIZED
        place = (flags, win32con.SW_SHOWMINIMIZED, pmin, pmax, normal)
    try:
        win32gui.SetWindowPlacement(hwnd, place)
    except Exception:
        return False
    return True
