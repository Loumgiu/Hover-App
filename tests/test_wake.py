"""Réveil réseau : forme du paquet magique, codes de réveil, enregistrement."""
import pytest

from app import wake


def test_paquet_magique():
    p = wake.magic_packet("aa:bb:cc:dd:ee:ff")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("aabbccddeeff") and p[-6:] == bytes.fromhex("aabbccddeeff")


@pytest.mark.parametrize("texte,attendu", [("AA-BB-CC-DD-EE-FF", "aa:bb:cc:dd:ee:ff"), ("aabb.ccdd.eeff", "aa:bb:cc:dd:ee:ff"),
                                           ("00:00:00:00:00:00", None), ("ff:ff:ff:ff:ff:ff", None), ("pas une adresse", None), ("aa:bb:cc", None)])
def test_adresse_physique(texte, attendu):
    assert wake.normalize_mac(texte) == attendu


def test_code_aller_retour():
    code = wake.make_code("Mon PC fixe", ["aa:bb:cc:dd:ee:ff", "11:22:33:44:55:66"])
    assert wake.parse_code(code) == {"name": "Mon PC fixe", "macs": ["aa:bb:cc:dd:ee:ff", "11:22:33:44:55:66"]}


@pytest.mark.parametrize("code", ["", "n'importe quoi", "hover-reveil:PC:", "hover-reveil:PC:zz:zz", "hover-reveil:PC:aa:bb:cc:dd:ee:ff,pas-une-mac"])
def test_code_invalide(code):
    assert wake.parse_code(code) is None


def test_enregistrer_reveiller_retirer(monkeypatch, tmp_path):
    monkeypatch.setattr(wake, "STORE", tmp_path / "w.json")
    monkeypatch.setattr(wake, "own_macs", lambda: ["00:11:22:33:44:55"])
    sent = []
    monkeypatch.setattr(wake, "send_magic", lambda macs: sent.append(macs) or 3)
    with pytest.raises(ValueError):
        wake.add("00:11:22:33:44:55")   # pas un code
    with pytest.raises(ValueError):
        wake.add(wake.make_code("Moi", ["00:11:22:33:44:55"]))   # c'est ce PC
    wake.add(wake.make_code("Fixe", ["aa:bb:cc:dd:ee:ff"]))
    assert [t["name"] for t in wake.load()] == ["Fixe"]
    assert wake.wake("Fixe") == 3 and sent == [["aa:bb:cc:dd:ee:ff"]]
    assert wake.wake("Fixe") == 0   # deuxième appui trop proche : ignoré
    with pytest.raises(KeyError):
        wake.wake("Inconnu")
    wake.remove("Fixe")
    assert wake.load() == []


def test_diffusion_sans_tailscale(monkeypatch):
    from collections import namedtuple
    A = namedtuple("A", "family address netmask broadcast ptp")
    import socket
    monkeypatch.setattr(wake.psutil, "net_if_addrs", lambda: {"Ethernet": [A(socket.AF_INET, "192.168.1.20", "255.255.255.0", None, None)],
                                                               "Tailscale": [A(socket.AF_INET, "100.64.0.5", "255.255.255.255", None, None)]})
    assert wake.broadcast_addresses() == ["255.255.255.255", "192.168.1.255"]
    assert wake._local_ips() == ["192.168.1.20"]
