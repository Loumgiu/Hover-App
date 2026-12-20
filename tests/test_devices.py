"""Association des téléphones : parcours normal et tentatives d'abus."""
import base64

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import devices, pin, winapi
from app.main import app

tel = TestClient(app, client=("192.168.1.50", 4000), base_url="http://192.168.1.20:8000")
pc = TestClient(app, client=("127.0.0.1", 4000), base_url="http://127.0.0.1:8000", headers={"x-hover-pc": "1"})


class Telephone:
    def __init__(self, bio=True, name="Samsung S25 é"):
        self.key, self.bio, self.name, self.id = ec.generate_private_key(ec.SECP256R1()), bio, name, None
        self.pub = base64.b64encode(self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()

    def pair(self, code, **remplace):
        corps = {"name": self.name, "pub": self.pub, "bio": self.bio, "mac": devices.mac(code, "pair", self.pub, "1" if self.bio else "0", self.name)}
        r = tel.post("/api/pair", json=corps | remplace)
        if r.status_code == 200:
            self.id = r.json()["id"]
            assert r.json()["mac"] == devices.mac(code, "paired", self.id)
        return r

    def defi(self):
        return tel.post("/api/device/challenge", json={"id": self.id}).json()["nonce"]

    def signer(self, nonce, ident=None):
        return base64.b64encode(self.key.sign(f"hover-login|{ident or self.id}|{nonce}".encode(), ec.ECDSA(hashes.SHA256()))).decode()

    def login(self, nonce=None, sig=None):
        nonce = nonce or self.defi()
        return tel.post("/api/device/login", json={"id": self.id, "nonce": nonce, "sig": sig or self.signer(nonce)})


@pytest.fixture
def avec_pin(tmp_path):
    avant, app.state.pin = app.state.pin, pin.PinGate(tmp_path / "pin.json")
    app.state.pin.set_pin("4321")
    yield
    app.state.pin = avant


def code():
    return pc.post("/pc/pair").json()["code"]


def test_parcours_complet(avec_pin):
    t = Telephone()
    assert t.pair(code()).status_code == 200
    r = t.login().json()
    assert r["unlocked"] is True                                                   # l'empreinte remplace le PIN
    h = {"x-token": r["token"]}
    assert tel.get("/api/windows", headers=h).status_code == 200
    etat = pc.get("/pc/state").json()["devices"]
    assert [(d["name"], d["online"]) for d in etat] == [("Samsung S25 é", True)] and "pub" not in etat[0]
    tel.post("/api/device/logout", headers=h)
    assert tel.get("/api/windows", headers=h).status_code == 401


def test_sans_verrouillage_d_ecran_le_pin_reste_demande(avec_pin):
    t = Telephone(bio=False)
    t.pair(code())
    r = t.login().json()
    h = {"x-token": r["token"]}
    assert r["unlocked"] is False and tel.get("/api/windows", headers=h).json()["detail"] == "PIN requis"
    session = tel.post("/api/login", headers=h, json={"pin": "4321"}).json()["session"]
    assert tel.get("/api/windows", headers=h | {"x-session": session}).status_code == 200


def test_code_unique_expire_et_limite(telephones_isoles):
    c = code()
    assert Telephone().pair(c).status_code == 200
    assert Telephone().pair(c).status_code == 403                                   # déjà utilisé
    c = code()
    for _ in range(devices.PAIR_TRIES):
        assert Telephone().pair("AAAAAAAAAAAA").status_code == 403
    assert Telephone().pair(c).status_code == 403                                   # trop d'essais : le bon code ne marche plus
    t = [0.0]
    telephones_isoles.clock = lambda: t[0]
    c = code()
    t[0] = devices.PAIR_SECONDS + 1
    assert Telephone().pair(c).status_code == 403 and pc.get("/pc/state").json()["left"] == 0


def test_cle_ou_empreinte_changees_en_route():
    """Quelqu'un sur le Wi-Fi remplace la clé, ou prétend que l'empreinte est vérifiée : la preuve ne correspond plus."""
    c, t = code(), Telephone(bio=False)
    assert t.pair(c, pub=Telephone().pub).status_code == 403
    assert t.pair(c, bio=True).status_code == 403
    assert t.pair(c, name="Autre").status_code == 403
    assert t.pair(c).status_code == 200


def test_defi_unique_et_personnel(telephones_isoles):
    a, b = Telephone(), Telephone()
    a.pair(code()); b.pair(code())
    n = a.defi()
    sig = a.signer(n)
    assert a.login(n, sig).status_code == 200 and a.login(n, sig).status_code == 403     # rejouer une connexion écoutée
    assert b.login(a.defi()).status_code == 403                                      # défi d'un autre téléphone
    n = a.defi()
    assert a.login(n, b.signer(n, a.id)).status_code == 403                          # mauvaise clé
    assert a.login(n).status_code == 403                                             # le défi raté est brûlé
    assert a.login(sig="pas du base64 !").status_code == 403
    t = [0.0]
    telephones_isoles.clock = lambda: t[0]
    n = a.defi(); t[0] = devices.NONCE_SECONDS + 1
    assert a.login(n).status_code == 403
    assert tel.post("/api/device/challenge", json={"id": "inconnu"}).status_code == 404


def test_retrait_coupe_l_acces_et_le_flux():
    t = Telephone()
    t.pair(code())
    tok = t.login().json()["token"]
    w = next(w for w in winapi.list_windows() if winapi.get_rect(w["hwnd"]))
    with tel.websocket_connect(f"/ws/{w['hwnd']}?token={tok}") as ws:
        assert pc.delete(f"/pc/devices/{t.id}").status_code == 200
        with pytest.raises(WebSocketDisconnect) as fin:
            while True:
                if ws.receive()["type"] == "websocket.close":
                    raise WebSocketDisconnect(4401)
        assert fin.value.code == 4401
    assert tel.get("/api/status", headers={"x-token": tok}).status_code == 401
    assert tel.post("/api/device/challenge", json={"id": t.id}).status_code == 404


def test_ancien_lien_desactivable(telephones_isoles):
    h = {"x-token": app.state.token}
    assert tel.get("/api/status", headers=h).status_code == 200
    pc.post("/pc/legacy", json={"on": False})
    assert tel.get("/api/status", headers=h).status_code == 401
    assert devices.Devices(telephones_isoles.path).legacy is False                   # retenu après un redémarrage


def test_fenetre_du_pc_reservee_au_pc():
    for c in (tel,
              TestClient(app, client=("127.0.0.1", 1), base_url="http://site-piege.fr:8000", headers={"x-hover-pc": "1"}),   # nom de domaine détourné vers 127.0.0.1
              TestClient(app, client=("192.168.1.50", 1), base_url="http://127.0.0.1:8000", headers={"x-hover-pc": "1"})):  # faux nom d'hôte
        assert c.get("/pc").status_code == 403 and c.get("/pc/state").status_code == 403 and c.post("/pc/pair").status_code == 403
    assert TestClient(app, client=("127.0.0.1", 1), base_url="http://127.0.0.1:8000").post("/pc/pair").status_code == 403   # formulaire d'un autre site
    assert pc.get("/pc").status_code == 200


def test_cles_et_demandes_invalides():
    rsa_like = base64.b64encode(b"n'importe quoi").decode()
    c = code()
    r = tel.post("/api/pair", json={"name": "x", "pub": rsa_like, "bio": True, "mac": devices.mac(c, "pair", rsa_like, "1", "x")})
    assert r.status_code == 403
    for chemin in ("/api/pair", "/api/device/challenge", "/api/device/login"):
        assert tel.post(chemin, content=b"[]").status_code == 400


def test_code_absent_du_reseau():
    """Le QR code met le code après « # » : le téléphone ne l'envoie pas en ouvrant la page."""
    r = pc.post("/pc/pair").json()
    assert len(r["code"]) == 12 and r["qr"]["lan"].startswith("<svg")
    assert tel.get("/pair").status_code == 200
