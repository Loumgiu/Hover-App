"""Ouvre la fenêtre Hover du PC (associer un téléphone), une vraie fenêtre Windows. Démarre Hover s'il ne tourne pas.
Version installée : le port est donné en argument, et Hover est lancé directement, sans la tâche planifiée du projet."""
import ctypes
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

PORT = sys.argv[1] if len(sys.argv) > 1 else None
URL, HERE = f"http://127.0.0.1:{PORT or 8000}/pc", Path(__file__).resolve().parent
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def show_existing() -> bool:
    """Ramène devant la fenêtre Hover déjà ouverte. Seules nos fenêtres comptent : un dossier « Hover » porte le même titre."""
    import win32con
    import win32gui
    found = []
    win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.GetWindowText(h) == "Hover" and win32gui.GetClassName(h).startswith("WindowsForms10.") else None, None)
    if not found:
        return False
    if win32gui.IsIconic(found[0]):
        win32gui.ShowWindow(found[0], win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(found[0])
    except win32gui.error:
        pass   # Windows refuse parfois de passer devant : la fenêtre reste dans la barre des tâches
    return True


def open_window() -> bool:
    """Affiche la page dans notre fenêtre et attend qu'on la ferme. False si ce PC ne le permet pas."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Hover.PC")   # sa propre place dans la barre des tâches
        import webview
        from webview.platforms import winforms
        if winforms.renderer != "edgechromium":   # composant WebView2 absent : l'ancien moteur ne saurait pas afficher la page
            return False
        webview.create_window("Hover", URL, width=560, height=840, min_size=(420, 560), background_color="#0b2c35", text_select=True)
        webview.start(gui="edgechromium", icon=str(HERE / "static" / "hover.ico"))
        return True
    except Exception:
        return False


def open_browser() -> None:
    """Secours : une fenêtre d'Edge sans barre d'adresse, ou le navigateur habituel."""
    edge = next((p for v in ("ProgramFiles(x86)", "ProgramFiles") if (p := Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe").exists()), None)
    if edge:
        subprocess.Popen([str(edge), f"--app={URL}", "--window-size=560,840"])
    else:
        webbrowser.open(URL)


def up() -> bool:
    try:
        return urllib.request.urlopen(URL, timeout=1).status == 200
    except OSError:
        return False


def main() -> None:
    if show_existing():
        return
    if not up():
        if PORT or subprocess.run(["schtasks", "/run", "/tn", "Hover"], capture_output=True, creationflags=HIDDEN).returncode:
            subprocess.Popen([sys.executable, str(HERE / "run.py"), "--port", PORT or "8000", "--log", "hover.log"], cwd=HERE, creationflags=HIDDEN)
        for _ in range(40):
            if up():
                break
            time.sleep(0.5)
    if not open_window():
        open_browser()


if __name__ == "__main__":
    main()
