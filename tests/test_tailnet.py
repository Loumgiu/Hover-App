import json

import pytest

from app import tailnet


def test_parse_ipv4():
    assert tailnet.parse_ipv4("100.115.2.14\n") == "100.115.2.14"
    assert tailnet.parse_ipv4("192.168.1.5\n") is None        # pas une adresse Tailscale
    assert tailnet.parse_ipv4("") is None
    assert tailnet.parse_ipv4("Logged out.\n") is None


def test_parse_dns_name():
    js = json.dumps({"Self": {"DNSName": "pc-salon.tail1234.ts.net."}})
    assert tailnet.parse_dns_name(js) == "pc-salon.tail1234.ts.net"
    assert tailnet.parse_dns_name("{}") is None
    assert tailnet.parse_dns_name("pas du json") is None


def test_choose_host():
    assert tailnet.choose_host("0.0.0.0", False, "100.1.2.3") == "0.0.0.0"
    assert tailnet.choose_host("0.0.0.0", True, "100.1.2.3") == "100.1.2.3"
    with pytest.raises(tailnet.TailscaleError):
        tailnet.choose_host("0.0.0.0", True, None)             # jamais d'écoute large par erreur


def test_cli_introuvable_ou_deconnecte(monkeypatch):
    def faux(cli, *a, **k):
        raise tailnet.TailscaleError("Logged out.")
    monkeypatch.setattr(tailnet, "_run", faux)
    with pytest.raises(tailnet.TailscaleError):
        tailnet.get_ip("x")


@pytest.mark.parametrize("reponse,attendu", [('{"BackendState": "Running"}', "on"), ('{"BackendState": "NeedsLogin"}', "off"), ("illisible", "off")])
def test_etat_de_tailscale(monkeypatch, reponse, attendu):
    monkeypatch.setattr(tailnet, "_run", lambda *a, **k: reponse)
    assert tailnet.state("x") == attendu and tailnet.state(None) == "absent"


def test_guide_tailscale_reserve_au_pc(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    ouvert = []
    monkeypatch.setattr(tailnet, "open_app", lambda: ouvert.append(1) or True)
    pc = TestClient(app, client=("127.0.0.1", 1), base_url="http://127.0.0.1:8000")
    tel = TestClient(app, client=("192.168.1.50", 1), base_url="http://192.168.1.20:8000", headers={"x-hover-pc": "1"})
    assert tel.post("/pc/tailscale").status_code == 403 and tel.get("/pc/store.svg").status_code == 403
    assert pc.post("/pc/tailscale").status_code == 403 and not ouvert   # sans l'en-tête : formulaire d'un autre site
    assert pc.post("/pc/tailscale", headers={"x-hover-pc": "1"}).status_code == 200 and ouvert
    assert pc.get("/pc/store.svg").content.startswith(b"<?xml")
