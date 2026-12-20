"""Mesure MANUELLE du débit d'images du flux bureau, sur une fenêtre animée. Usage : python tests/bench_stream.py [secondes]"""
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tempfile  # noqa: E402

from app import pin, winapi  # noqa: E402
from app.main import app  # noqa: E402

app.state.pin = pin.PinGate(Path(tempfile.mkdtemp()) / "sans_pin.json")   # mesure locale : on ne touche pas au vrai PIN

duree = float(sys.argv[1]) if len(sys.argv) > 1 else 6
proc = subprocess.Popen([sys.executable, str(Path(__file__).with_name("anim_target.py"))])
try:
    hwnd = 0
    for _ in range(60):
        time.sleep(0.25)
        hwnd = next((w["hwnd"] for w in winapi.list_windows() if w["title"] == "RD Anim Cible"), 0)
        if hwnd:
            break
    assert hwnd, "fenêtre animée introuvable"
    time.sleep(0.8)
    tok = app.state.token
    client = TestClient(app)
    client.post(f"/api/windows/{hwnd}/focus", headers={"x-token": tok})
    with client.websocket_connect(f"/ws/{hwnd}?token={tok}&max_width=1280&quality=70") as ws:
        n = nbytes = 0
        fin = time.time() + 1.0
        while time.time() < fin:            # chauffe 1 s
            ws.receive()
        t0 = time.time()
        while time.time() - t0 < duree:
            m = ws.receive()
            if m.get("bytes"):
                n += 1
                nbytes += len(m["bytes"])
        d = time.time() - t0
    print(f"{n / d:.1f} images/s | {nbytes / d / 1024:.0f} Ko/s | {nbytes / max(n, 1) / 1024:.0f} Ko/image")
finally:
    proc.kill()
