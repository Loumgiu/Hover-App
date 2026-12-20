import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import capture, display
from app.main import app


@pytest.fixture
def ecran(tmp_path, monkeypatch):
    """Faux écran : aucune rotation réelle pendant les tests."""
    monkeypatch.setattr(display, "STATE_FILE", tmp_path / "rot.json")
    etat = SimpleNamespace(orientation=display.DMDO_DEFAULT, appels=[], accepte=True)
    monkeypatch.setattr(display, "device_of_window", lambda hwnd: "\\\\.\\DISPLAY1")
    monkeypatch.setattr(display, "_mode", lambda device: SimpleNamespace(DisplayOrientation=etat.orientation))

    def appliquer(device, orientation):
        etat.appels.append(orientation)
        if etat.accepte:
            etat.orientation = orientation
        return etat.accepte
    monkeypatch.setattr(display, "_apply", appliquer)
    return etat


def test_pivoter_memorise_l_etat_puis_restaure(ecran):
    assert display.rotate_portrait(1) is True
    assert ecran.orientation == display.DMDO_270 and display.is_rotated()
    assert json.loads(display.STATE_FILE.read_text())["orientation"] == display.DMDO_DEFAULT   # écrit pour pouvoir tout remettre
    assert display.restore() is True
    assert ecran.orientation == display.DMDO_DEFAULT and not display.is_rotated()


def test_deja_en_portrait_ou_deja_pivote_ne_touche_a_rien(ecran):
    ecran.orientation = display.DMDO_90
    assert display.rotate_portrait(1) is True and ecran.appels == [] and not display.is_rotated()   # rien à remettre ensuite
    ecran.orientation = display.DMDO_DEFAULT
    display.rotate_portrait(1)
    display.rotate_portrait(1)
    assert ecran.appels == [display.DMDO_270]                                                       # pas de double rotation


def test_pilote_qui_refuse_ne_laisse_aucune_trace(ecran):
    ecran.accepte = False
    assert display.rotate_portrait(1) is False
    assert not display.is_rotated()


def test_restauration_sans_rotation_est_sans_effet(ecran):
    assert display.restore() is True and ecran.appels == []


def test_restauration_au_demarrage_apres_arret_brutal(ecran):
    display.STATE_FILE.write_text(json.dumps({"device": "\\\\.\\DISPLAY1", "orientation": 0}), encoding="utf-8")
    ecran.orientation = display.DMDO_270                       # l'écran est resté pivoté
    assert display.restore() is True and ecran.orientation == display.DMDO_DEFAULT
    assert not display.is_rotated()


def test_capture_recree_ses_ecrans_apres_rotation():
    avant = capture._sct()
    assert capture._sct() is avant
    capture.refresh()
    assert capture._sct() is not avant


def test_api_rotation_controle_les_entrees():
    c, h = TestClient(app), {"x-token": app.state.token}
    assert c.post("/api/display/rotate", json={"hwnd": 1}).status_code == 401
    assert c.post("/api/display/rotate", headers=h, json={}).status_code == 400
    assert c.post("/api/display/rotate", headers=h, json={"hwnd": 123456789}).status_code == 404
