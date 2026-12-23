import json
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import auth, capture, inputs, winapi
from app.main import app
from app.winapi import Rect

client = TestClient(app)
TOKEN = app.state.token


def test_map_point_centre_et_bords():
    r = Rect(100, 50, 800, 600)
    assert inputs.map_point(0.5, 0.5, r) == (500, 350)
    assert inputs.map_point(0, 0, r) == (100, 50)
    assert inputs.map_point(1, 1, r) == (899, 649)      # dernier pixel, pas hors fenêtre
    assert inputs.map_point(-3, 9, r) == (100, 649)     # valeurs hors plage ramenées dans la fenêtre


def test_vk_codes():
    assert inputs.vk_code("enter") == 0x0D
    assert inputs.vk_code("F5") == 0x74
    assert inputs.vk_code("a") == 0x41
    assert inputs.vk_code("inconnue") is None


def test_check_token():
    assert auth.check("abc", "abc")
    assert not auth.check("abd", "abc")
    assert not auth.check(None, "abc")
    assert not auth.check("", "abc")


def test_api_refuse_sans_jeton():
    assert client.get("/api/windows").status_code == 401
    assert client.get("/api/windows", headers={"x-token": "faux"}).status_code == 401
    assert client.post("/api/windows/1/focus").status_code == 401


def test_api_liste_avec_jeton():
    r = client.get("/api/windows", headers={"x-token": TOKEN})
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_focus_fenetre_inexistante():
    r = client.post("/api/windows/999999999/focus", headers={"x-token": TOKEN})
    assert r.status_code == 404


def test_page_accueil_sans_jeton():
    assert client.get("/").status_code == 200


def test_capture_jpeg_et_reduction():
    frame = capture.grab_raw(Rect(0, 0, 640, 480))
    jpeg, size = capture.encode(frame, max_width=320)
    assert jpeg[:2] == b"\xff\xd8"          # signature JPEG
    assert size == (320, 240)


def test_comparaison_exacte_des_images():
    a = capture.Frame(b"\x00" * 400, 10, 10)
    assert a.same_as(capture.Frame(b"\x00" * 400, 10, 10))
    assert not a.same_as(capture.Frame(b"\x00" * 399 + b"\x01", 10, 10))   # 1 seul octet différent
    assert not a.same_as(capture.Frame(b"\x00" * 400, 20, 5))               # même taille mémoire, autre forme
    assert not a.same_as(None)


def test_taille_de_sortie():
    f = capture.Frame(b"", 1920, 1080)
    assert capture.output_size(f, 1280) == (1280, 720)
    assert capture.output_size(f, 3840) == (1920, 1080)      # jamais d'agrandissement


def test_ws_refuse_sans_jeton():
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/1?token=faux"):
            pass


def test_ws_recoit_geometrie_et_image():
    wins = [w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"])]
    assert wins, "aucune fenêtre visible pour tester"
    with client.websocket_connect(f"/ws/{wins[0]['hwnd']}?token={TOKEN}&max_width=400") as ws:
        geo = ws.receive_json()
        while geo["type"] in ("hello", "input", "win", "cursor", "state"):   # annonces du serveur, ou un champ de saisie actif sur le vrai bureau
            geo = ws.receive_json()
        assert geo["type"] == "geometry" and geo["width"] <= 400
        while "text" in (m := ws.receive()):       # quelqu'un utilise le PC : une annonce peut aussi passer avant la première image
            assert json.loads(m["text"])["type"] in ("input", "win", "cursor", "state", "geometry")
        assert m["bytes"][:2] == b"\xff\xd8"


# ---- Mode Trackpad ----

def test_clamp_point_borne_a_la_fenetre():
    r = Rect(100, 50, 800, 600)
    assert inputs.clamp_point(-500, -500, r) == (100, 50)
    assert inputs.clamp_point(5000, 5000, r) == (899, 649)
    assert inputs.clamp_point(300, 200, r) == (300, 200)


def test_relative_target_deplacement_et_bornes():
    r = Rect(0, 0, 1000, 500)
    assert inputs.relative_target(500, 250, 30.4, -10.6, r) == (530, 239)
    assert inputs.relative_target(990, 10, 100, -100, r) == (999, 0)   # ne sort pas de la fenêtre


def test_normalize_cursor():
    r = Rect(100, 100, 400, 200)
    assert inputs.normalize_cursor(300, 200, r) == (0.5, 0.5)
    assert inputs.normalize_cursor(99, 150, r) is None       # à gauche de la fenêtre
    assert inputs.normalize_cursor(500, 150, r) is None      # bord droit exclu


def test_apk_sans_jeton_et_sans_secret():
    """Un nouveau téléphone doit pouvoir l'installer avant d'être associé : elle ne doit donc rien contenir de secret."""
    import io
    import zipfile
    from app import main
    r = client.get("/app.apk")
    if not main.APK.exists():
        assert r.status_code == 404
        return
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert not any(TOKEN.encode() in z.read(n) for n in z.namelist())


def test_styles_servis_et_revalides():
    c = TestClient(app)
    page = c.get("/").text
    for f in ("skins.css", "skins.js"):
        assert f"/static/{f}" in page
        r = c.get(f"/static/{f}")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"   # sinon le téléphone garderait un ancien style
    assert "classique" not in page and "classique" not in c.get("/static/skins.js").text   # style retiré en 1.28
    js = c.get("/static/skins.js").text
    for style in ("levitation", "machine", "affiche", "immersion", "volets", "horizon"):
        assert f"'{style}'" in page and f"    {style}: {{ nom:" in js and f"    {style}(h, L)" in js and f'[data-skin="{style}"]' in c.get("/static/skins.css").text
    for police in ("unbounded", "figtree", "chivo", "vt323", "anton", "archivo"):
        assert f"fonts/{police}.woff2" in c.get("/static/skins.css").text
        assert c.get(f"/static/fonts/{police}.woff2").status_code == 200


def test_version_change_avec_l_interface(tmp_path, monkeypatch):
    import os
    from app import main
    (tmp_path / "index.html").write_text("a"); (tmp_path / "skins.css").write_text("b")
    monkeypatch.setattr(main, "STATIC", tmp_path)
    avant = main.ui_version()
    assert main.ui_version() == avant   # stable tant que rien ne change : pas de rechargement en boucle
    t = (tmp_path / "skins.css").stat().st_mtime + 10
    os.utime(tmp_path / "skins.css", (t, t))
    assert main.ui_version() != avant


def test_ws_envoie_les_mesures_et_repond_au_calage_d_horloge():
    wins = [w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"])]
    assert wins, "aucune fenêtre visible pour tester"
    with client.websocket_connect(f"/ws/{wins[0]['hwnd']}?token={TOKEN}&max_width=400&v=2") as ws:
        ws.send_json({"t": "hello", "protocol": 3, "features": ["stats"]})
        ws.send_json({"t": "ping", "c": 123.5})
        stats, pong, n = None, None, 0
        for _ in range(60):
            m = ws.receive()
            if m.get("bytes"):
                n = int.from_bytes(m["bytes"][1:5], "big")
                ws.send_json({"t": "ack", "n": n})
                continue
            msg = json.loads(m["text"])
            if msg["type"] == "pong":
                pong = msg
                ws.send_json({"t": "clock", "off": 0, "rtt": 10})
                ws.send_json({"t": "m", "f": [[n or 1, 1, 2, 3]]})
                ws.send_json({"t": "m", "f": "n'importe quoi"})        # mal formé : sans effet
                ws.send_json({"t": "clock"})
            if msg["type"] == "stats":
                stats = msg
                break
        assert pong and pong["c"] == 123.5 and isinstance(pong["s"], float)
        assert stats and {"fps", "kbps", "capture", "encoder", "route"} <= stats.keys() and stats["route"]["kind"] in ("local", "wifi", "unknown")


def test_ws_annonce_ses_capacites_et_n_envoie_les_mesures_qu_a_qui_les_comprend():
    wins = [w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"])]
    with client.websocket_connect(f"/ws/{wins[0]['hwnd']}?token={TOKEN}&max_width=400&v=2") as ws:   # un ancien téléphone : aucune annonce de sa part
        premier = ws.receive_json()
        assert premier["type"] == "hello" and premier["protocol"] >= 3 and {"stats", "cursor_shape", "win_size", "state"} <= set(premier["features"])
        import time as t
        fin, vus = t.monotonic() + 2.4, set()
        while t.monotonic() < fin:
            ws.send_json({"t": "ping", "c": 1}); t.sleep(0.2)   # une fenêtre immobile n'envoie rien : le pong réveille la boucle
            m = ws.receive()
            if m.get("bytes"):
                ws.send_json({"t": "ack", "n": int.from_bytes(m["bytes"][1:5], "big")})
            elif m.get("text"):
                vus.add(json.loads(m["text"])["type"])
        assert "stats" not in vus


def test_image_redemandee_par_nack_est_renvoyee_telle_quelle():
    wins = [w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"])]
    with client.websocket_connect(f"/ws/{wins[0]['hwnd']}?token={TOKEN}&max_width=400&v=2") as ws:
        premiere = None
        for _ in range(200):
            m = ws.receive()
            if m.get("bytes"):
                premiere = m["bytes"]
                break
        assert premiere, "aucune image reçue"
        ws.send_json({"t": "nack", "n": [int.from_bytes(premiere[1:5], "big"), 999999]})   # une image connue, une inconnue
        import time as t
        fin = t.monotonic() + 3
        while t.monotonic() < fin:
            ws.send_json({"t": "ping", "c": 1})
            m = ws.receive()
            if m.get("bytes") == premiere:
                return
            if m.get("bytes"):
                ws.send_json({"t": "ack", "n": int.from_bytes(m["bytes"][1:5], "big")})
        raise AssertionError("l'image redemandée n'est pas revenue")


def test_demande_arrivee_par_les_deux_liaisons_n_est_traitee_qu_une_fois(monkeypatch):
    """Le téléphone envoie ses demandes par UDP et par WebSocket : le double ne doit pas refaire d'image complète."""
    import time as t
    from app import video
    demandes = []
    monkeypatch.setattr(video.Stream, "key", lambda self: demandes.append(1))
    wins = [w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"])]
    with client.websocket_connect(f"/ws/{wins[0]['hwnd']}?token={TOKEN}&max_width=400&v=2") as ws:
        for m in ({"t": "keyframe", "k": 7}, {"t": "keyframe", "k": 7}, {"t": "keyframe", "k": 8}, {"t": "keyframe"}, {"t": "keyframe"}):   # sans numéro : ancien téléphone
            ws.send_json(m)
        fin = t.monotonic() + 3
        while len(demandes) < 4 and t.monotonic() < fin:
            t.sleep(0.05)
        t.sleep(0.2)
    assert len(demandes) == 4
