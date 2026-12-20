"""Test de bout en bout MANUEL : pilote une fenêtre Tk à nous via le WebSocket (prend souris/clavier ~5 s).
Usage : python tests/e2e_input.py <dossier temporaire>"""
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import winapi  # noqa: E402
from app.main import app  # noqa: E402

tmp = Path(sys.argv[1]); tmp.mkdir(parents=True, exist_ok=True)
out = tmp / "cible.txt"; out.unlink(missing_ok=True)
proc = subprocess.Popen([sys.executable, str(Path(__file__).with_name("e2e_target.py")), str(out)])
try:
    hwnd = 0
    for _ in range(60):
        time.sleep(0.25)
        hwnd = next((w["hwnd"] for w in winapi.list_windows() if w["title"] == "RD Test Cible"), 0)
        if hwnd:
            break
    assert hwnd, "fenêtre cible introuvable"
    time.sleep(0.5)
    TEXT = "Bonjour le monde, ceci est un test long 0123456789 é à ç œ 😀\nLigne 2"
    client = TestClient(app)
    tok = {"x-token": app.state.token}
    assert client.post(f"/api/windows/{hwnd}/focus", headers=tok).json()["focused"]
    with client.websocket_connect(f"/ws/{hwnd}?token={app.state.token}") as ws:
        ws.receive_json(); ws.receive_bytes()
        ws.send_json({"t": "click", "x": 0.5, "y": 0.5})
        ws.send_json({"t": "click", "x": 0.3, "y": 0.3, "button": "right"})
        ws.send_json({"t": "scroll", "x": 0.5, "y": 0.5, "notches": -2})
        ws.send_json({"t": "key", "keys": ["escape"]})
        ws.send_json({"t": "click", "x": 0.5, "y": 0.5})
        # Trackpad : déplacement relatif, clic / clic droit / molette à la position du curseur
        ws.send_json({"t": "rmove", "dx": -100, "dy": -50})
        ws.send_json({"t": "cclick", "button": "left"})
        ws.send_json({"t": "cclick", "button": "right"})
        ws.send_json({"t": "cscroll", "notches": 3})
        ws.send_json({"t": "rmove", "dx": -99999, "dy": -99999})   # doit rester dans la fenêtre
        ws.send_json({"t": "click", "x": 0.5, "y": 0.5})
        ws.send_json({"t": "text", "text": TEXT})
        ws.send_json({"t": "key", "keys": ["ctrl", "s"]})
        time.sleep(2.5)
        cursor = None
        for _ in range(300):   # le serveur doit annoncer la position du curseur (0..1 dans la fenêtre)
            msg = ws.receive()
            if msg.get("text") and '"cursor"' in msg["text"]:
                import json
                cursor = json.loads(msg["text"])
                if cursor["x"] is not None:
                    break
    assert cursor and cursor["x"] is not None and 0 <= cursor["x"] <= 1, f"position du curseur non reçue : {cursor}"
    got = out.read_text(encoding="utf-8")
    body, log = got.split("\n--LOG--\n")
    print("texte reçu :", repr(body)); print("journal    :", log.replace("\n", " | "))
    assert body == TEXT, "le texte tapé à distance diffère"
    assert "click_gauche" in log and "click_droit" in log and "molette -240" in log
    assert "molette 360" in log, "cscroll (trackpad) non reçu"
    assert log.count("click_gauche") >= 4, "cclick (trackpad) non reçu"
    print("OK : clics, clic droit, molette, saisie Unicode et raccourci fonctionnent")
finally:
    proc.kill()
