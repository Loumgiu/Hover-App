"""Hover en arrière-plan : une icône près de l'horloge, comme les applications qui restent ouvertes en silence.

Lance le serveur s'il ne tourne pas (et le relance s'il s'arrête), affiche l'état dans l'infobulle et propose :
ouvrir Hover (associer un téléphone), installer une mise à jour, démarrer avec Windows, quitter.
Usage : hover_tray.pyw [port] [--open]
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import winreg
from ctypes import wintypes as wt
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
PORT = ARGS[0] if ARGS else "8000"
URL = f"http://127.0.0.1:{PORT}/pc/state"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "Hover"

user32, shell32, kernel32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
WM_COMMAND, WM_TIMER, WM_DESTROY, WM_APP = 0x111, 0x113, 0x2, 0x8000
TRAY, SET_TIP, SET_BALLOON, DO_QUIT = WM_APP + 1, WM_APP + 2, WM_APP + 3, WM_APP + 4
WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_LBUTTONUP, NIN_BALLOONUSERCLICK = 0x203, 0x205, 0x202, 0x405
ID_OPEN, ID_UPDATE, ID_AUTO, ID_QUIT = 1, 2, 3, 4


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON),
                ("szTip", wt.WCHAR * 128), ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256), ("uVersion", wt.UINT),
                ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD), ("guid", ctypes.c_ubyte * 16), ("hBalloonIcon", wt.HICON)]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.CreatePopupMenu.restype = wt.HMENU
user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID]
user32.DestroyMenu.argtypes = [wt.HMENU]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
kernel32.GetModuleHandleW.restype = wt.HINSTANCE

state = {"tip": "Hover", "update": None, "notified": None, "installing": False}
hwnd_global = None
nid = NOTIFYICONDATA()


# ---------------------------------------------------------------- serveur
def server_state() -> dict | None:
    try:
        req = urllib.request.Request(URL, headers={"x-hover-pc": "1"})
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def start_server() -> None:
    subprocess.Popen([sys.executable, str(HERE / "run.py"), "--port", PORT, "--log", "hover.log"], cwd=HERE, creationflags=HIDDEN)


def stop_server() -> None:
    import psutil
    for c in psutil.net_connections("tcp"):
        if c.status == "LISTEN" and c.laddr.port == int(PORT) and c.pid:
            try:
                psutil.Process(c.pid).terminate()
            except psutil.Error:
                pass


def open_window() -> None:
    subprocess.Popen([sys.executable, str(HERE / "hover_pc.pyw"), PORT], cwd=HERE, creationflags=HIDDEN)


# ---------------------------------------------------------------- démarrage avec Windows
def startup_links() -> list[Path]:
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
    return [p for p in folder.glob("Hover*.lnk")] if folder.exists() else []


def autostart_on() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return bool(startup_links())


def set_autostart(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" "{Path(__file__).resolve()}" {PORT}')
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass
    if not on:
        for p in startup_links():
            try:
                p.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------- icône
def notify(msg: int) -> None:
    shell32.Shell_NotifyIconW(msg, ctypes.byref(nid))


def set_tip(text: str) -> None:
    nid.uFlags = 0x1 | 0x2 | 0x4   # message, icône, infobulle
    nid.szTip = text[:127]
    notify(1)   # NIM_MODIFY


def balloon(title: str, text: str) -> None:
    nid.uFlags = 0x1 | 0x2 | 0x4 | 0x10
    nid.szInfoTitle, nid.szInfo, nid.dwInfoFlags = title[:63], text[:255], 0x1
    notify(1)
    nid.uFlags = 0x1 | 0x2 | 0x4


def refresh_loop() -> None:
    """Dans un fil à part : relance le serveur s'il s'est arrêté, met l'infobulle à jour, cherche une mise à jour toutes les 6 h."""
    last_check = -1e9
    while True:
        s = server_state()
        if s is None and not state["installing"]:
            start_server()
            time.sleep(6)
            s = server_state()
        n = sum(1 for d in (s or {}).get("devices", []) if d.get("online")) if s else 0
        total = len((s or {}).get("devices", []))
        if s is None:
            state["tip"] = "Hover : arrêté"
        elif n:
            state["tip"] = f"Hover : {n} téléphone{'s' if n > 1 else ''} connecté{'s' if n > 1 else ''}"
        else:
            state["tip"] = f"Hover : prêt ({total} téléphone{'s' if total > 1 else ''} associé{'s' if total > 1 else ''})"
        if time.monotonic() - last_check > 6 * 3600:
            last_check = time.monotonic()
            try:
                from app import updater
                info = updater.check(force=True)
                state["update"] = info["latest"] if info["available"] and info["installable"] else None
                if state["update"] and state["notified"] != state["update"]:
                    state["notified"] = state["update"]
                    user32.PostMessageW(hwnd_global, SET_BALLOON, 0, 0)
            except Exception:
                pass
        user32.PostMessageW(hwnd_global, SET_TIP, 0, 0)
        time.sleep(5)


def install_update() -> None:
    def run():
        try:
            from app import updater
            state["installing"] = True
            updater.install()
        except Exception:
            state["installing"] = False
    threading.Thread(target=run, daemon=True).start()


def show_menu(hwnd) -> None:
    menu = user32.CreatePopupMenu()
    user32.AppendMenuW(menu, 0, ID_OPEN, "Ouvrir Hover (associer un téléphone)")
    if state["update"]:
        user32.AppendMenuW(menu, 0, ID_UPDATE, f"Installer la mise à jour {state['update']}")
    user32.AppendMenuW(menu, 0x800, 0, None)   # séparateur
    user32.AppendMenuW(menu, 0x8 if autostart_on() else 0, ID_AUTO, "Démarrer avec Windows")
    user32.AppendMenuW(menu, 0x800, 0, None)
    user32.AppendMenuW(menu, 0, ID_QUIT, "Quitter Hover")
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    user32.SetForegroundWindow(hwnd)   # sinon le menu ne se ferme pas quand on clique ailleurs
    user32.TrackPopupMenu(menu, 0x0, pt.x, pt.y, 0, hwnd, None)
    user32.DestroyMenu(menu)


def wndproc(hwnd, msg, wparam, lparam):
    if msg == TRAY:
        if lparam in (WM_LBUTTONDBLCLK, NIN_BALLOONUSERCLICK):
            if lparam == NIN_BALLOONUSERCLICK and state["update"]:
                install_update()
            else:
                open_window()
        elif lparam == WM_RBUTTONUP:
            show_menu(hwnd)
        return 0
    if msg == WM_COMMAND:
        cmd = wparam & 0xFFFF
        if cmd == ID_OPEN:
            open_window()
        elif cmd == ID_UPDATE:
            balloon("Hover", "Installation de la mise à jour… Hover redémarre tout seul.")
            install_update()
        elif cmd == ID_AUTO:
            set_autostart(not autostart_on())
        elif cmd == ID_QUIT:
            user32.PostMessageW(hwnd, DO_QUIT, 0, 0)
        return 0
    if msg == DO_QUIT:
        stop_server()
        notify(2)   # NIM_DELETE
        user32.PostQuitMessage(0)
        return 0
    if msg == SET_TIP:
        set_tip(state["tip"])
        return 0
    if msg == SET_BALLOON:
        balloon("Hover", f"La version {state['update']} est disponible. Clique ici pour l'installer.")
        return 0
    if msg == WM_DESTROY:
        notify(2)
        user32.PostQuitMessage(0)
        return 0
    if msg == TASKBAR_CREATED:   # l'explorateur a redémarré : on remet l'icône
        notify(0)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


TASKBAR_CREATED = user32.RegisterWindowMessageW("TaskbarCreated")
_proc = WNDPROC(wndproc)   # gardé en vie : sinon Windows rappelle une fonction effacée


def main() -> None:
    global hwnd_global
    mutex = kernel32.CreateMutexW(None, False, f"Local\\HoverTray{PORT}")
    if kernel32.GetLastError() == 183:   # déjà lancé
        if "--open" in sys.argv:
            open_window()
        return
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASS()
    wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = _proc, hinst, "HoverTrayWindow"
    user32.RegisterClassW(ctypes.byref(wc))
    hwnd_global = user32.CreateWindowExW(0, "HoverTrayWindow", "Hover", 0, 0, 0, 0, 0, None, None, hinst, None)
    icon = user32.LoadImageW(None, str(HERE / "static" / "hover.ico"), 1, 0, 0, 0x10 | 0x40)   # IMAGE_ICON, depuis le fichier, taille par défaut
    nid.cbSize, nid.hWnd, nid.uID, nid.uCallbackMessage, nid.hIcon = ctypes.sizeof(nid), hwnd_global, 1, TRAY, icon
    nid.uFlags, nid.szTip = 0x1 | 0x2 | 0x4, "Hover"
    notify(0)   # NIM_ADD
    threading.Thread(target=refresh_loop, daemon=True).start()
    if "--open" in sys.argv:
        threading.Timer(3, open_window).start()
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
