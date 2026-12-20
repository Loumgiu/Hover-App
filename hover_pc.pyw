"""Ouvre la fenêtre Hover du PC (associer un téléphone). Démarre Hover s'il ne tourne pas.
Version installée : le port est donné en argument, et Hover est lancé directement, sans la tâche planifiée du projet."""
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


def up() -> bool:
    try:
        return urllib.request.urlopen(URL, timeout=1).status == 200
    except OSError:
        return False


if not up():
    if PORT or subprocess.run(["schtasks", "/run", "/tn", "Hover"], capture_output=True, creationflags=HIDDEN).returncode:
        subprocess.Popen([sys.executable, str(HERE / "run.py"), "--port", PORT or "8000", "--log", "hover.log"], cwd=HERE, creationflags=HIDDEN)
    for _ in range(40):
        if up():
            break
        time.sleep(0.5)
edge = next((p for v in ("ProgramFiles(x86)", "ProgramFiles") if (p := Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe").exists()), None)
if edge:
    subprocess.Popen([str(edge), f"--app={URL}", "--window-size=560,840"])
else:
    webbrowser.open(URL)
