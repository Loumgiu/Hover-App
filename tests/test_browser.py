import functools
import http.server
import json
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import browser
from app.main import app

SITE = Path(__file__).parent / "site"


# ---- Logique pure ----

@pytest.mark.parametrize("raw,attendu", [
    ("youtube.com", "https://youtube.com"),
    ("https://a.fr/x?y=1", "https://a.fr/x?y=1"),
    ("HTTP://X.COM", "HTTP://X.COM"),
    ("localhost:3000", "http://localhost:3000"),
    ("192.168.1.1/admin", "http://192.168.1.1/admin"),
    ("  mon site  ", "https://duckduckgo.com/?q=mon+site"),
    ("bonjour", "https://duckduckgo.com/?q=bonjour"),
])
def test_normalize_url_ok(raw, attendu):
    assert browser.normalize_url(raw) == attendu


@pytest.mark.parametrize("raw", ["javascript:alert(1)", "JAVASCRIPT:alert(1)", "file:///C:/x", "data:text/html,hi",
                                 "about:blank", "ftp://x.com", "view-source:https://a.fr", "", "   ", "a" * 3000])
def test_normalize_url_refuse(raw):
    with pytest.raises(ValueError):
        browser.normalize_url(raw)


def test_playwright_key():
    assert browser.playwright_key(["ctrl", "c"]) == "Control+c"
    assert browser.playwright_key(["enter"]) == "Enter"
    assert browser.playwright_key(["f5"]) == "F5"
    assert browser.playwright_key(["ctrl", "inconnue"]) is None
    assert browser.playwright_key([]) is None


def test_shortcuts_defaut_et_fichier_invalide(tmp_path, monkeypatch):
    monkeypatch.setattr(browser, "SHORTCUTS_FILE", tmp_path / "absent.json")
    assert browser.load_shortcuts() == browser.DEFAULT_SHORTCUTS
    bad = tmp_path / "bad.json"; bad.write_text("pas du json")
    monkeypatch.setattr(browser, "SHORTCUTS_FILE", bad)
    assert browser.load_shortcuts() == browser.DEFAULT_SHORTCUTS
    evil = tmp_path / "evil.json"; evil.write_text(json.dumps([{"name": "x", "url": "javascript:alert(1)"}]))
    monkeypatch.setattr(browser, "SHORTCUTS_FILE", evil)
    assert browser.load_shortcuts() == browser.DEFAULT_SHORTCUTS      # un raccourci dangereux invalide tout le fichier
    ok = tmp_path / "ok.json"; ok.write_text(json.dumps([{"name": "Mon site", "url": "exemple.fr", "mobile": False}]))
    monkeypatch.setattr(browser, "SHORTCUTS_FILE", ok)
    assert browser.load_shortcuts() == [{"name": "Mon site", "url": "https://exemple.fr", "mobile": False}]


# ---- Essai réel avec Edge (ignoré si Edge est absent) ----

@pytest.fixture(scope="module")
def site():
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(SITE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    srv.shutdown()


@pytest.fixture
def live(tmp_path, site):
    if not browser.find_edge():
        pytest.skip("Edge introuvable")
    old = app.state.browser
    app.state.browser = browser.BrowserManager(profile=tmp_path / "profil")
    with TestClient(app) as c:   # une seule boucle d'événements pour tout le test (Playwright y est lié)
        c.headers["x-token"] = app.state.token
        yield c
    app.state.browser = old


def titre(c, tab_id):
    return next(t["title"] for t in c.get("/api/browser/tabs").json() if t["id"] == tab_id)


def attendre_titre(c, tab_id, contient, delai=5):
    fin = time.time() + delai
    while time.time() < fin:
        t = titre(c, tab_id)
        if contient in t:
            return t
        time.sleep(0.2)
    pytest.fail(f"titre attendu contenant {contient!r}, obtenu {t!r}")


def attendre(condition, delai):
    """Attend qu'une condition devienne vraie (machine chargée : les délais sont larges)."""
    fin = time.time() + delai
    while time.time() < fin:
        if condition():
            return True
        time.sleep(0.2)
    return condition()


def defilement(c, tab_id, delai=5):
    """Attend que la page ait défilé et renvoie la position (scrollY lue dans le titre)."""
    fin = time.time() + delai
    while time.time() < fin:
        y = int(re.search(r"scroll:(\d+)\|", titre(c, tab_id)).group(1))
        if y > 0:
            return y
        time.sleep(0.2)
    return 0


def test_api_refuse_sans_jeton(live):
    assert live.get("/api/browser/tabs", headers={"x-token": "faux"}).status_code == 401
    assert live.post("/api/browser/tabs", headers={"x-token": "faux"}, json={"url": "a.fr"}).status_code == 401


def test_adresses_dangereuses_refusees_par_l_api(live):
    for url in ("javascript:alert(1)", "file:///C:/Windows/win.ini", "data:text/html,x"):
        assert live.post("/api/browser/tabs", json={"url": url}).status_code == 400
    assert live.get("/api/browser/tabs").json() == []      # aucun onglet n'a été créé


def test_raccourcis(live):
    r = live.get("/api/browser/shortcuts").json()
    assert r and all({"name", "url", "mobile"} <= set(s) for s in r)


def test_parcours_complet_telephone(live, site):
    r = live.post("/api/browser/tabs", json={"url": site, "mobile": True})
    assert r.status_code == 200
    tab_id = r.json()["id"]
    assert "MOBILE" in attendre_titre(live, tab_id, "MOBILE")          # identité et largeur téléphone

    with live.websocket_connect(f"/ws/browser/{tab_id}?token={app.state.token}") as ws:
        geo = next(m for m in iter(ws.receive_json, None) if m["type"] == "geometry")   # (un message « info » peut précéder)
        assert (geo["width"], geo["height"]) == (780, 1688)            # haute définition (x2)
        assert next(m for m in iter(ws.receive, None) if m.get("bytes"))["bytes"][:2] == b"\xff\xd8"

        # la page de test place le bouton à (195, 340) et le champ à (195, 245) sur 390 x 844
        ws.send_json({"t": "click", "x": 195 / 390, "y": 340 / 844})
        ws.send_json({"t": "click", "x": 195 / 390, "y": 340 / 844})
        attendre_titre(live, tab_id, "clics:2|")
        ws.send_json({"t": "click", "x": 195 / 390, "y": 245 / 844})
        ws.send_json({"t": "text", "text": "Bonjour é à 😀"})
        attendre_titre(live, tab_id, "saisie:Bonjour é à 😀|")
        ws.send_json({"t": "key", "keys": ["ctrl", "a"]})
        ws.send_json({"t": "key", "keys": ["backspace"]})
        attendre_titre(live, tab_id, "saisie:|")
        ws.send_json({"t": "scroll", "x": 0.5, "y": 0.7, "notches": -3})
        assert defilement(live, tab_id) > 0
        ws.send_json({"t": "scroll", "x": 0.5, "y": 0.7, "notches": 10})   # remonte tout en haut
        attendre_titre(live, tab_id, "scroll:0|")

    assert live.post(f"/api/browser/tabs/{tab_id}/go", json={"url": "javascript:alert(1)"}).status_code == 400
    assert live.get(f"/api/browser/tabs/{tab_id}/thumb").content[:2] == b"\xff\xd8"
    assert live.delete(f"/api/browser/tabs/{tab_id}").status_code == 200
    assert live.get("/api/browser/tabs").json() == []
    assert live.delete(f"/api/browser/tabs/{tab_id}").status_code == 409


def test_onglet_ordinateur_et_limite(live, site):
    bureau = live.post("/api/browser/tabs", json={"url": site, "mobile": False}).json()["id"]
    assert "BUREAU" in attendre_titre(live, bureau, "BUREAU")
    for _ in range(browser.MAX_TABS - 1):
        assert live.post("/api/browser/tabs", json={"url": site}).status_code == 200
    assert live.post("/api/browser/tabs", json={"url": site}).status_code == 409   # 7e onglet refusé


def test_ws_navigateur_refuse_sans_jeton(live, site):
    from starlette.websockets import WebSocketDisconnect
    tab_id = live.post("/api/browser/tabs", json={"url": site}).json()["id"]
    with pytest.raises(WebSocketDisconnect):
        with live.websocket_connect(f"/ws/browser/{tab_id}?token=faux"):
            pass


# ---- Cache d'Edge ----

def test_purge_caches_garde_les_connexions(tmp_path):
    prof = tmp_path / "profil"
    cache = {"Default/Cache/data_0": 1000, "Default/Code Cache/js/a": 500, "GrShaderCache/b": 200,
             "Default/Service Worker/CacheStorage/c": 300}
    garde = {"Default/Cookies": 10, "Default/Local Storage/leveldb/x": 20, "Default/IndexedDB/y": 30,
             "Default/Service Worker/Database/z": 40, "Local State": 5}
    for rel, n in {**cache, **garde}.items():
        f = prof / rel; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b"x" * n)
    assert browser.purge_caches(prof) == sum(cache.values())
    assert not any((prof / rel).exists() for rel in cache)
    assert all((prof / rel).exists() for rel in garde)       # cookies et stockage des sites intacts
    assert browser.purge_caches(prof) == 0                    # rien à supprimer la 2e fois
    assert browser.purge_caches(tmp_path / "absent") == 0     # profil inexistant : pas d'erreur


def test_edge_s_arrete_et_vide_son_cache_apres_le_dernier_onglet(live, site, monkeypatch):
    monkeypatch.setattr(browser, "IDLE_SECONDS", 0.5)
    mgr = app.state.browser
    cache = mgr.profile / "Default" / "Cache"
    tab_id = live.post("/api/browser/tabs", json={"url": site}).json()["id"]
    assert attendre(lambda: cache.exists(), 15), "Edge n'a pas créé son cache"      # Edge tourne et écrit son cache
    live.delete(f"/api/browser/tabs/{tab_id}")
    attendre(lambda: mgr._ctx is None, 30)
    assert mgr._ctx is None                                              # Edge s'est arrêté tout seul
    assert not cache.exists()                                            # et son cache a été supprimé
    assert live.post("/api/browser/tabs", json={"url": site}).status_code == 200   # il redémarre à la demande


# ---- Fluidité et forme de l'écran ----

def test_defilement_fluide_en_pixels_et_forme_de_l_ecran(live, site):
    tab_id = live.post("/api/browser/tabs", json={"url": site, "mobile": True}).json()["id"]
    with live.websocket_connect(f"/ws/browser/{tab_id}?token={app.state.token}") as ws:
        # la page émulée prend la forme de l'écran réel du téléphone (largeur 390 conservée)
        ws.send_json({"t": "viewport", "w": 412, "h": 700})
        geo = None
        for _ in range(60):   # l'image nette suit le changement de forme ; on borne le nombre de messages lus
            m = ws.receive()
            if m.get("text") and json.loads(m["text"])["type"] == "geometry":
                geo = json.loads(m["text"])
                if geo["height"] == round(390 * 700 / 412) * 2:
                    break
        assert geo and (geo["width"], geo["height"]) == (780, round(390 * 700 / 412) * 2)
        # défilement par pixels, pas par crans de 100 px
        ws.send_json({"t": "scroll", "x": 0.5, "y": 0.5, "dy": -37})
        assert attendre(lambda: "scroll:37|" in titre(live, tab_id), 8), titre(live, tab_id)
    assert app.state.browser.tabs[tab_id].size["height"] == round(390 * 700 / 412)


def test_le_telephone_est_prevenu_quand_un_champ_de_saisie_est_actif(live, site):
    tab_id = live.post("/api/browser/tabs", json={"url": site, "mobile": True}).json()["id"]
    attendre_titre(live, tab_id, "MOBILE")

    def etat_suivant(ws, attendu, limite=80):
        for _ in range(limite):
            m = ws.receive()
            if m.get("text"):
                j = json.loads(m["text"])
                if j["type"] == "input" and j["on"] == attendu:
                    return True
        return False

    with live.websocket_connect(f"/ws/browser/{tab_id}?token={app.state.token}") as ws:
        ws.send_json({"t": "click", "x": 195 / 390, "y": 245 / 844})        # le champ de la page de test
        assert etat_suivant(ws, True), "le serveur n'a pas signalé le champ de saisie"
        ws.send_json({"t": "click", "x": 195 / 390, "y": 340 / 844})        # le bouton : plus de clavier
        assert etat_suivant(ws, False), "le serveur n'a pas signalé la sortie du champ"


def test_onglet_cree_a_la_forme_de_l_ecran_et_pas_de_flou_alterne(live, site):
    r = live.post("/api/browser/tabs", json={"url": site, "mobile": True, "w": 412, "h": 700})
    assert r.status_code == 200
    tab_id = r.json()["id"]
    assert app.state.browser.tabs[tab_id].size == {"width": 390, "height": round(390 * 700 / 412)}   # dès la création
    assert live.post("/api/browser/tabs", json={"url": site, "w": "x", "h": 1}).status_code == 400

    # un champ de saisie qui clignote ne doit pas faire alterner images nettes et floues : toutes les images
    # reçues pour un changement isolé sont à la définition nette (pas de petite image rapide)
    from PIL import Image
    import io
    with live.websocket_connect(f"/ws/browser/{tab_id}?token={app.state.token}") as ws:
        ws.send_json({"t": "click", "x": 195 / 390, "y": 245 / 844})
        time.sleep(2)                                                       # focus + curseur qui clignote
        ws.send_json({"t": "viewport", "w": 412, "h": 600})                 # repère : provoque un message certain
        largeurs, fin = [], round(390 * 600 / 412) * 2
        for _ in range(200):
            m = ws.receive()
            if m.get("bytes"):
                largeurs.append(Image.open(io.BytesIO(m["bytes"])).size[0])
            elif m.get("text") and json.loads(m["text"]).get("height") == fin:
                break
    assert largeurs and all(w == 780 for w in largeurs), largeurs
