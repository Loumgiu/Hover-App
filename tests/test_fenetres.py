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


# ---- Fenêtres adaptées : sauvegarde sur disque ----
def _fenetre(racine, titre):
    import tkinter as tk
    import win32gui
    root = tk.Toplevel(racine)
    root.title(titre)
    root.geometry("500x400+150+150")
    root.update()
    hwnd = win32gui.GetParent(root.winfo_id())
    return root, hwnd, win32gui


def test_fenetre_remise_comme_avant_apres_un_plantage(tmp_path, monkeypatch, racine_tk):
    from app import winapi
    monkeypatch.setattr(winapi, "STATE_FILE", tmp_path / ".windows.json")
    root, hwnd, g = _fenetre(racine_tk, "RD Test Plantage")
    try:
        avant = g.GetWindowRect(hwnd)
        assert winapi.size_window(hwnd, "phone", 0.5)
        root.update()
        assert g.GetWindowRect(hwnd) != avant and (tmp_path / ".windows.json").exists()   # sur disque avant même de bouger
        winapi._saved_places.clear(); winapi._modes.clear()                              # Hover plante : la mémoire est perdue
        assert winapi.restore_saved_windows() == 1
        root.update()
        assert g.GetWindowRect(hwnd) == avant and not (tmp_path / ".windows.json").exists()
    finally:
        root.destroy()


def test_une_autre_fenetre_au_meme_numero_est_laissee_tranquille(tmp_path, monkeypatch, racine_tk):
    import json
    from app import winapi
    monkeypatch.setattr(winapi, "STATE_FILE", tmp_path / ".windows.json")
    root, hwnd, g = _fenetre(racine_tk, "RD Test Numero")
    try:
        winapi.size_window(hwnd, "phone", 0.5)
        root.update()
        apres = g.GetWindowRect(hwnd)
        data = json.loads((tmp_path / ".windows.json").read_text())
        data[str(hwnd)]["pid"] += 1                                                      # le numéro appartient maintenant à un autre programme
        (tmp_path / ".windows.json").write_text(json.dumps(data))
        winapi._saved_places.clear(); winapi._modes.clear()
        assert winapi.restore_saved_windows() == 0
        root.update()
        assert g.GetWindowRect(hwnd) == apres
    finally:
        root.destroy()


def test_fichier_d_etat_abime_ou_vide(tmp_path, monkeypatch):
    from app import winapi
    monkeypatch.setattr(winapi, "STATE_FILE", tmp_path / ".windows.json")
    assert winapi.restore_saved_windows() == 0                                           # pas de fichier
    for contenu in ("pas du json", "[]", '{"12": {"place": 5}}', '{"abc": {}}'):
        (tmp_path / ".windows.json").write_text(contenu)
        assert winapi.restore_saved_windows() == 0


def test_restauration_normale_vide_le_fichier(tmp_path, monkeypatch, racine_tk):
    from app import winapi
    monkeypatch.setattr(winapi, "STATE_FILE", tmp_path / ".windows.json")
    root, hwnd, g = _fenetre(racine_tk, "RD Test Normal")
    try:
        avant = g.GetWindowRect(hwnd)
        winapi.size_window(hwnd, "screen", 0.5)
        assert (tmp_path / ".windows.json").exists()
        assert winapi.restore_window(hwnd)
        root.update()
        assert g.GetWindowRect(hwnd) == avant and not (tmp_path / ".windows.json").exists()
    finally:
        root.destroy()


def test_petits_mouvements_ne_se_perdent_pas(monkeypatch):
    """Dix déplacements de 0,4 px doivent faire avancer le pointeur de 4 px, pas de 0."""
    from app import inputs
    from app.winapi import Rect
    pos = {"p": (500, 500)}
    monkeypatch.setattr(inputs, "cursor_pos", lambda: pos["p"])
    monkeypatch.setattr(inputs, "move_to", lambda x, y: pos.update(p=(x, y)))
    inputs._carry.update(x=0.0, y=0.0, at=None)
    rect = Rect(0, 0, 1920, 1080)
    for _ in range(10):
        inputs.move_relative(0.4, -0.4, rect)
    assert pos["p"] == (504, 496)
