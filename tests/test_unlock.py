"""Déverrouillage à distance : l'aide n'agit que sur un écran réellement verrouillé, et garde le code chiffré."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from app import unlock_helper as uh


class FakeDesk:
    def __init__(self, name="Winlogon"): self.name, self.log = name, []
    def desktop(self): return self.name
    def frame(self, w=1280, q=60): return b"\xff\xd8JPEG"
    def type_text(self, t): self.log.append(("type", t))
    def press(self, k): self.log.append(("press", k))
    def click(self, x, y): self.log.append(("click", x, y))


@pytest.fixture
def serveur(tmp_path):
    state = {"desk": FakeDesk(), "logonui": True}
    vault = uh.Vault(tmp_path / "s.bin", enc=lambda b: b[::-1], dec=lambda b: b[::-1])
    service = uh.Service(state["desk"], vault, 1, logonui=lambda s: state["logonui"])
    service._cache = (0.0, False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), uh.make_handler(service, "cle"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None, key="cle"):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"x-key": key})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    yield call, state, service, vault
    srv.shutdown()


def test_cle_obligatoire(serveur):
    call, *_ = serveur
    assert call("GET", "/state", key="mauvaise")[0] == 401 and call("GET", "/state", key="")[0] == 401


def test_rien_ne_se_passe_si_l_ecran_n_est_pas_verrouille(serveur):
    call, state, service, _ = serveur
    for desk, logonui in (("Default", True), ("Winlogon", False)):   # bureau normal ; fenêtre UAC (pas d'écran de connexion)
        state["desk"].name, state["logonui"], service._cache = desk, logonui, (0.0, False)
        assert json.loads(call("GET", "/state")[1])["locked"] is False
        for path, body in (("/type", {"text": "x"}), ("/press", {"key": "enter"}), ("/click", {"x": .5, "y": .5}), ("/unlock", {})):
            assert call("POST", path, body)[0] == 409
        assert call("GET", "/frame")[0] == 409
    assert state["desk"].log == []


def test_ecran_verrouille(serveur):
    call, state, service, _ = serveur
    assert json.loads(call("GET", "/state")[1])["locked"] is True
    assert call("GET", "/frame")[1].startswith(b"\xff\xd8")
    assert call("POST", "/type", {"text": "abc"})[0] == 200 and call("POST", "/press", {"key": "enter"})[0] == 200 and call("POST", "/click", {"x": 9, "y": -1})[0] == 200
    assert call("POST", "/press", {"key": "win"})[0] == 400   # pas de touche hors liste
    assert state["desk"].log == [("type", "abc"), ("press", "enter"), ("click", 1.0, 0.0)]


def test_code_memorise_et_deverrouillage(serveur, monkeypatch):
    call, state, service, vault = serveur
    monkeypatch.setattr(uh.time, "sleep", lambda s: None)
    assert call("POST", "/unlock", {})[0] == 404   # rien de mémorisé
    assert call("POST", "/secret", {"text": ""})[0] == 400
    assert call("POST", "/secret", {"text": "mon code é€"})[0] == 200
    assert "mon code" not in vault.path.read_bytes().decode("utf-8", "ignore")   # stocké transformé, pas en clair
    assert json.loads(call("GET", "/state")[1])["has_secret"] is True
    assert call("POST", "/unlock", {})[0] == 200
    assert state["desk"].log == [("press", "shift"), ("type", "mon code é€"), ("press", "enter")]
    assert call("POST", "/forget", {})[0] == 200 and not vault.has()


def test_le_code_n_apparait_dans_aucune_reponse(serveur):
    call, *_ = serveur
    call("POST", "/secret", {"text": "SECRET123"})
    for path in ("/state",):
        assert b"SECRET123" not in call("GET", path)[1]


def test_plan_de_frappe():
    table = {"a": (0x41, 0), "A": (0x41, 1), "@": (0x30, 6)}
    assert uh.plan_text("aA@é", lambda c: table.get(c)) == [("vk", 0x41, 0), ("vk", 0x41, 1), ("vk", 0x30, 6), ("uni", "é")]


@pytest.mark.skipif(__import__("os").name != "nt", reason="chiffrement Windows")
def test_chiffrement_windows_aller_retour(tmp_path):
    v = uh.Vault(tmp_path / "s.bin")
    v.store("code Windows 1234")
    assert b"1234" not in v.path.read_bytes() and v.read() == "code Windows 1234"
