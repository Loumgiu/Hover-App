"""Recette de sécurité du cahier des charges (§6.2) : ce qui ne doit jamais circuler, jamais s'écrire, jamais s'ouvrir."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import devices, pin
from app.main import app
from tests import test_devices
from tests.test_devices import Telephone, pc


class Enregistreur:
    """Se place devant le serveur et garde tout ce qui entre et tout ce qui sort, comme le ferait un espion sur le réseau."""
    def __init__(self, application):
        self.app, self.vu = application, []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.vu.append(scope["path"].encode() + b"?" + scope.get("query_string", b""))
            self.vu.extend(b"%s: %s" % kv for kv in scope["headers"])

            async def lire():
                m = await receive()
                self.vu.append(m.get("body", b""))
                return m

            async def ecrire(m):
                self.vu.append(m.get("body", b"") or b"")
                self.vu.extend(b"%s: %s" % kv for kv in m.get("headers", []))
                await send(m)
            return await self.app(scope, lire, ecrire)
        return await self.app(scope, receive, send)


@pytest.fixture
def espion(monkeypatch, tmp_path):
    avant, app.state.devices = app.state.devices, devices.Devices(tmp_path / "d.json")
    avant_pin, app.state.pin = app.state.pin, pin.PinGate(tmp_path / "pin.json")
    app.state.pin.set_pin("4321")
    e = Enregistreur(app)
    monkeypatch.setattr(test_devices, "tel", TestClient(e, client=("192.168.1.50", 4000), base_url="http://192.168.1.20:8000"))
    yield e
    app.state.devices, app.state.pin = avant, avant_pin


def test_le_code_d_association_ne_circule_jamais_sur_le_reseau(espion):
    code = pc.post("/pc/pair").json()["code"]                 # ce que le PC affiche, sur le PC seulement
    t = Telephone()
    assert t.pair("WRONGCODE123").status_code == 403           # une tentative ratée
    assert t.pair(code).status_code == 200
    token = t.login().json()["token"]
    test_devices.tel.get("/api/windows", headers={"x-token": token})
    tout = b"\n".join(espion.vu)
    assert code.encode() not in tout and code.lower().encode() not in tout                # ni requête, ni en-tête, ni réponse
    assert b"WRONGCODE123" not in tout
    assert devices.mac(code, "pair", t.pub, "1", t.name).encode() in tout                 # seule la preuve (HMAC) voyage


def test_la_page_d_association_ne_recoit_pas_le_code(espion):
    code = pc.post("/pc/pair").json()["code"]
    r = test_devices.tel.get("/pair")                          # l'adresse du QR a le code après « # » : le navigateur ne l'envoie pas
    assert r.status_code == 200 and code not in r.text


def un_pin(tmp_path, t):
    g = pin.PinGate(tmp_path / "pin.json", clock=lambda: t[0])
    g.set_pin("4321")
    return g


def test_pin_cinq_erreurs_puis_blocage_de_cinq_minutes(tmp_path):
    t = [0.0]
    g = un_pin(tmp_path, t)
    for _ in range(4):
        assert g.login("0000") == (None, 0)
    assert g.login("0000") == (None, 300)                       # cinquième erreur : blocage
    assert g.login("4321")[0] is None                           # même le bon PIN est refusé pendant le blocage
    t[0] = 299
    assert g.login("4321")[0] is None
    t[0] = 301
    assert g.login("4321")[0] is not None                       # le blocage a fini


def test_session_de_douze_heures_et_perdue_au_redemarrage(tmp_path):
    t = [0.0]
    g = un_pin(tmp_path, t)
    session, _ = g.login("4321")
    assert g.is_valid(session)
    t[0] = 12 * 3600 - 1
    assert g.is_valid(session)
    t[0] = 12 * 3600 + 1
    assert not g.is_valid(session)
    t[0] = 0
    session, _ = g.login("4321")
    assert not pin.PinGate(g.path, clock=lambda: t[0]).is_valid(session)   # nouveau serveur : plus aucune session


def test_aucune_adresse_authentifiee_dans_les_erreurs(espion):
    r = test_devices.tel.get("/api/windows", headers={"x-token": "mauvais-jeton-secret"})
    assert r.status_code == 401 and "mauvais-jeton-secret" not in r.text


def test_le_diagnostic_n_expose_aucun_secret(espion):
    code = pc.post("/pc/pair").json()["code"]
    t = Telephone()
    t.pair(code)
    token = t.login().json()["token"]
    r = test_devices.tel.post("/api/diagnostic", headers={"x-token": token}, json={"stats": {"encoder": f"x token={token}"}, "app": {"ui": token}})
    assert r.status_code == 200
    assert token not in r.text and app.state.token not in r.text and not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}:\d+", r.text)
    assert pc.get("/pc/diagnostic").status_code == 200
    assert test_devices.tel.post("/api/diagnostic", json={}).status_code == 401              # sans jeton : refusé
