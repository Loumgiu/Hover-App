import json
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import categories, pin, winapi
from app.main import app

client = TestClient(app)
TOKEN = app.state.token
H = {"x-token": TOKEN}


# ---- PIN (logique pure, horloge simulée) ----

@pytest.fixture
def gate(tmp_path):
    t = [0.0]
    g = pin.PinGate(tmp_path / "p.json", max_fails=3, lock_seconds=60, session_ttl=100, clock=lambda: t[0])
    g.t = t
    g.set_pin("1234")
    return g


def test_pin_format_refuse():
    for bad in ("123", "abcd", "123456789", "12 34", ""):
        with pytest.raises(ValueError):
            pin.PinGate(pin.Path("inutile.json")).set_pin(bad)


def test_pin_jamais_stocke_en_clair(gate):
    assert "1234" not in gate.path.read_text(encoding="utf-8")


def test_pin_bon_et_mauvais(gate):
    assert gate.login("0000") == (None, 0)
    session, retry = gate.login("1234")
    assert session and retry == 0 and gate.is_valid(session)
    assert not gate.is_valid("session-inventee")


def test_pin_blocage_apres_erreurs_meme_avec_le_bon_code(gate):
    assert gate.login("1") == (None, 0)
    assert gate.login("0000") == (None, 0)
    assert gate.login("1111") == (None, 60)          # 3e erreur : blocage
    session, retry = gate.login("1234")              # le bon code est refusé pendant le blocage
    assert session is None and retry > 0
    gate.t[0] = 61
    assert gate.login("1234")[0]                     # blocage levé


def test_session_expire(gate):
    s = gate.login("1234")[0]
    gate.t[0] = 101
    assert not gate.is_valid(s)


def test_sans_pin_configure_tout_est_ouvert(tmp_path):
    assert pin.PinGate(tmp_path / "absent.json").is_valid(None)


# ---- Catégories ----

def test_categories():
    assert categories.categorize("chrome") == "Navigateurs"
    assert categories.categorize("Code") == "Dev"
    assert categories.categorize("discord") == "Réseaux"
    assert categories.categorize("explorer") == "Fichiers"
    assert categories.categorize("truc_inconnu") == "Outils"
    assert categories.categorize("") == "Outils"
    assert set(categories.ORDER) >= {"Navigateurs", "Dev", "Réseaux", "Fichiers", "Outils"}


# ---- API ----

def test_status_exige_le_jeton_mais_pas_le_pin():
    assert client.get("/api/status").status_code == 401
    r = client.get("/api/status", headers=H)
    assert r.status_code == 200 and r.json()["pin_required"] is False and r.json()["unlocked"] is True


def test_fenetres_ont_une_categorie():
    wins = client.get("/api/windows", headers=H).json()
    assert wins and all(w["category"] in categories.ORDER for w in wins)


def test_parcours_pin_complet(pin_isole):
    pin_isole.set_pin("4321")
    assert {k: v for k, v in client.get("/api/status", headers=H).json().items() if k != "version"} == {
        "pin_required": True, "unlocked": False, "categories": categories.ORDER}
    r = client.get("/api/windows", headers=H)
    assert r.status_code == 401 and r.json()["detail"] == "PIN requis"
    assert client.post("/api/login", headers=H, json={"pin": "0000"}).status_code == 401
    ok = client.post("/api/login", headers=H, json={"pin": "4321"})
    assert ok.status_code == 200
    h = {**H, "x-session": ok.json()["session"]}
    assert client.get("/api/windows", headers=h).status_code == 200
    assert client.get("/api/status", headers=h).json()["unlocked"] is True


def test_login_sans_jeton_refuse(pin_isole):
    pin_isole.set_pin("4321")
    assert client.post("/api/login", json={"pin": "4321"}).status_code == 401


def test_blocage_429(pin_isole):
    pin_isole.set_pin("4321")
    codes = [client.post("/api/login", headers=H, json={"pin": "0000"}).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    r = client.post("/api/login", headers=H, json={"pin": "4321"})   # même bon code : bloqué
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_ws_exige_la_session_quand_un_pin_existe(pin_isole):
    w = next(w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"]))
    pin_isole.set_pin("4321")
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/{w['hwnd']}?token={TOKEN}"):
            pass
    session = pin_isole.login("4321")[0]
    with client.websocket_connect(f"/ws/{w['hwnd']}?token={TOKEN}&session={session}") as ws:
        types = []   # l'ordre dépend du bureau réel (un champ de saisie actif envoie « input » avant l'image ; l'image est un message binaire)
        for _ in range(6):
            msg = ws.receive()
            if msg.get("text"):
                types.append(json.loads(msg["text"])["type"])
            if "geometry" in types:
                break
        assert "geometry" in types


def test_miniature():
    assert client.get("/api/windows/1/thumb").status_code == 401
    assert client.get("/api/windows/999999999/thumb", headers=H).status_code == 404
    w = next(w for w in winapi.list_windows() if not w["minimized"])
    r = client.get(f"/api/windows/{w['hwnd']}/thumb", headers=H)
    assert r.status_code in (200, 204)
    if r.status_code == 200:
        assert r.content[:2] == b"\xff\xd8"


def test_grande_miniature(monkeypatch):
    """La fenêtre mise en avant demande une image plus large, gardée à part de la petite."""
    from app import thumbs
    tailles = []
    monkeypatch.setattr(thumbs, "_cache", {}); monkeypatch.setattr(winapi, "window_exists", lambda h: True)
    monkeypatch.setattr(thumbs, "_snapshot", lambda h, w: tailles.append(w) or b"\xff\xd8%d" % w)
    for q, w in (("", 560), ("?big=1", thumbs.WIDE), ("", 560), ("?big=1", thumbs.WIDE)):
        assert client.get("/api/windows/5/thumb" + q, headers=H).content == b"\xff\xd8%d" % w
    assert tailles == [560, thumbs.WIDE]


def test_ordre_des_fenetres(monkeypatch):
    """De vraies petites fenêtres, empilées dans l'ordre demandé ; une « toujours visible » et une réduite ne bougent pas."""
    import win32con
    import win32gui
    style = win32con.WS_OVERLAPPEDWINDOW
    wins = [win32gui.CreateWindowEx(0, "Static", f"HoverOrdre{i}", style, 10, 10, 200, 120, 0, 0, 0, None) for i in range(5)]
    try:
        for h in wins:
            win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
        a, b, c, haut, reduite = wins
        garder = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
        win32gui.SetWindowPos(haut, win32con.HWND_TOPMOST, 0, 0, 0, 0, garder)
        win32gui.ShowWindow(reduite, win32con.SW_SHOWMINNOACTIVE)
        monkeypatch.setattr(winapi, "focus_window", lambda h: win32gui.SetWindowPos(h, win32con.HWND_TOP, 0, 0, 0, 0, garder))

        def ordre():
            return [w["hwnd"] for w in winapi.list_windows() if w["hwnd"] in (a, b, c)]
        for voulu in ([b, a, c], [c, b, a], [a, b, c]):
            win32gui.PumpWaitingMessages()   # sinon, dans la suite complète, Windows juge ce fil « figé » et set_order ignore ses fenêtres
            winapi.set_order([haut, *voulu, reduite, 999999999])   # appel direct : ces fenêtres appartiennent au fil du test
            assert ordre() == voulu
        assert winapi._is_topmost(haut) and not any(winapi._is_topmost(h) for h in (a, b, c)) and win32gui.IsIconic(reduite)
    finally:
        for h in wins:
            win32gui.DestroyWindow(h)


def test_route_ordre(monkeypatch):
    recu = []
    monkeypatch.setattr(winapi, "set_order", recu.append)
    assert client.post("/api/windows/order", headers=H, json={"hwnds": [3, "1", 2]}).json() == {"ok": True} and recu == [[3, 1, 2]]
    assert client.post("/api/windows/order", json={"hwnds": []}).status_code == 401
    assert client.post("/api/windows/order", headers=H, json={"x": 1}).status_code == 400
