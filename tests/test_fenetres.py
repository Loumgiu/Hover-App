import sys

import pytest
from fastapi.testclient import TestClient

from app import uia, winapi
from app.main import app


def test_forme_telephone_dans_la_zone_utile():
    w, h = winapi.fit_size(390 / 844, 1920, 1040)           # écran large : la hauteur limite
    assert h <= 1040 and abs(w / h - 390 / 844) < 0.02
    w, h = winapi.fit_size(0.2, 1920, 1040)                  # téléphone très étroit : largeur minimale
    assert w == winapi.MIN_FIT_WIDTH
    w, h = winapi.fit_size(1.4, 800, 600)                    # format paysage sur petit écran : tout tient
    assert w <= 800 and h <= 600
    assert winapi.fit_size(50, 1920, 1040)[0] <= 1920        # proportions absurdes : bornées
    w, h = winapi.fit_size(2340 / 1080, 1920, 1040)          # téléphone couché (vidéo) : fenêtre large qui tient dans l'écran
    assert w <= 1920 and h <= 1040 and abs(w / h - 2340 / 1080) < 0.03


def test_fit_puis_restore_sans_fenetre():
    assert winapi.fit_window(123456789, 0.5) is False
    assert winapi.restore_window(123456789) is False
    assert winapi.is_fitted(123456789) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows seulement")
def test_api_fit_valide_les_entrees():
    c, h = TestClient(app), {"x-token": app.state.token}
    assert c.post("/api/windows/1/fit", json={"w": 390, "h": 844}).status_code == 401      # jeton obligatoire
    assert c.post("/api/windows/1/fit", headers=h, json={"w": 390}).status_code == 400       # corps incomplet
    assert c.post("/api/windows/1/fit", headers=h, json={"w": 390, "h": 0}).status_code == 400
    assert c.post("/api/windows/123456789/fit", headers=h, json={"w": 390, "h": 844}).status_code == 404
    assert c.post("/api/windows/123456789/restore", headers=h).json() == {"fitted": False, "rotated": False}   # rien à rétablir


def test_champ_de_saisie_sans_uia_ne_plante_pas(monkeypatch):
    def boom():
        raise RuntimeError("UIA indisponible")
    monkeypatch.setattr(uia, "_focused_editable", boom)
    monkeypatch.setattr(uia, "_broken", False)
    assert uia.focused_editable() is False                   # erreur ponctuelle : simplement « pas de champ »


def test_champ_modifiable_reconnu(monkeypatch):
    class El:
        def __init__(self, ctype, focusable=True, readonly=None):
            self.ctype, self.focusable, self.readonly = ctype, focusable, readonly

        def GetCurrentPropertyValue(self, prop):
            return self.ctype if prop == uia._PROP_CONTROL_TYPE else self.focusable

        def GetCurrentPattern(self, _):
            if self.readonly is None:
                raise RuntimeError("pas de motif")
            outer = self

            class P:
                def QueryInterface(self, _):
                    return type("V", (), {"CurrentIsReadOnly": outer.readonly})()
            return P()

    mod = type("M", (), {"IUIAutomationValuePattern": object})
    assert uia._is_editable(El(uia._UIA_EDIT, readonly=False), mod)
    assert uia._is_editable(El(uia._UIA_DOCUMENT), mod)                        # zone de texte riche sans motif « valeur »
    assert not uia._is_editable(El(uia._UIA_EDIT, readonly=True), mod)         # lecture seule
    assert not uia._is_editable(El(50000), mod)                                # bouton, liste…
    assert not uia._is_editable(El(uia._UIA_EDIT, focusable=False), mod)


def test_formats_de_fenetre():
    assert winapi.window_size("screen", 0.5, 1920, 1040) == (1920, 1040)       # écran entier : toute la zone utile
    assert winapi.window_size("phone", 1040 / 1920, 1040, 1920) == (1040, 1920)   # téléphone : plein écran en portrait
    assert winapi.window_size("phone", 0.8, 1040, 1920) == (1040, 1300)    # clavier ouvert : zone plus large, la fenêtre suit sans bandes
    assert winapi.window_size("desktop", 0.5, 2560, 1400) == (1920, 1080)      # ordinateur classique
    w, h = winapi.window_size("desktop", 0.5, 1280, 720)                        # petit écran : réduit en gardant 16:9
    assert w <= 1280 and h <= 720 and abs(w / h - 16 / 9) < 0.02
    assert winapi.window_size("fit", 390 / 844, 1920, 1040) == winapi.fit_size(390 / 844, 1920, 1040)
    assert winapi.size_window(123456789, "screen") is False and winapi.size_window(1, "inconnu") is False


def test_api_size_valide_les_entrees():
    c, h = TestClient(app), {"x-token": app.state.token}
    assert c.post("/api/windows/1/size", json={"mode": "screen"}).status_code == 401
    assert c.post("/api/windows/1/size", headers=h, json={}).status_code == 400
    assert c.post("/api/windows/1/size", headers=h, json={"mode": "bizarre"}).status_code == 400
    assert c.post("/api/windows/1/size", headers=h, json={"mode": "fit", "w": 390}).status_code == 400
    assert c.post("/api/windows/123456789/size", headers=h, json={"mode": "screen"}).status_code == 404
