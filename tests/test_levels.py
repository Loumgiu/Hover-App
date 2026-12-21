from app import audio, pclevels, winapi


def test_le_bureau_entier_est_une_fenetre_toujours_presente():
    assert winapi.window_exists(winapi.DESKTOP) and winapi.is_foreground(winapi.DESKTOP) and winapi.focus_window(winapi.DESKTOP)
    r = winapi.get_rect(winapi.DESKTOP)
    assert (r.left, r.top) == (0, 0) and r.width >= 640 and r.height >= 480


def test_les_reglages_sont_bornes_et_le_son_coupe_par_hover_n_est_pas_touche(monkeypatch, tmp_path):
    calls = []

    class Vol:
        def SetMasterVolumeLevelScalar(self, v, _): calls.append(("volume", v))
        def SetMute(self, m, _): calls.append(("mute", m))
        def GetMasterVolumeLevelScalar(self): return 0.5
        def GetMute(self): return 1

    monkeypatch.setattr(audio, "_volume", lambda: Vol())
    monkeypatch.setattr(pclevels, "brightness", lambda value=None: calls.append(("lum", value)) if value is not None else None)
    monkeypatch.setattr(pclevels, "mixer", lambda *a: [])
    state = tmp_path / "mute"
    monkeypatch.setattr(audio, "STATE_FILE", state)
    state.write_text("{}")                       # le téléphone écoute : Hover a coupé le son
    out = pclevels.apply({"volume": 250, "brightness": -5, "muted": False})
    assert calls == [("volume", 1.0), ("lum", 0)]
    assert out == {"volume": 50, "muted": True, "listening": True, "brightness": None, "apps": []}


def test_un_ecran_momentanement_muet_garde_son_curseur(monkeypatch):
    monkeypatch.setattr(pclevels, "_wmi", lambda value: None)
    answers = iter([50, None, None, 30])
    monkeypatch.setattr(pclevels, "_ddc", lambda value: next(answers))
    monkeypatch.setattr(pclevels, "_known", None)
    monkeypatch.setattr(pclevels, "PAUSE", 0)
    assert pclevels.brightness() == 50          # lu
    assert pclevels.brightness() == 50          # l'écran ne répond pas : dernière valeur, pas « indisponible »
    assert pclevels.brightness(30) == 30        # réglage qui passe au deuxième essai


def test_le_melangeur_regroupe_les_sessions_d_un_programme(monkeypatch):
    class Vol:
        def __init__(self): self.v, self.m = 1.0, 0
        def SetMasterVolume(self, v, _): self.v = v
        def SetMute(self, m, _): self.m = m
        def GetMasterVolume(self): return self.v
        def GetMute(self): return self.m

    a, b, sys_ = Vol(), Vol(), Vol()
    monkeypatch.setattr(pclevels, "_sessions", lambda: [("system", sys_, None), ("opera.exe", a, None), ("opera.exe", b, None)])
    rows = pclevels.mixer("opera.exe", 40, True)
    assert [r["name"] for r in rows] == ["Opera", "Sons du système"]
    assert (a.v, b.v, a.m, b.m, sys_.v) == (0.4, 0.4, 1, 1, 1.0)
    assert rows[0] == {"id": "opera.exe", "name": "Opera", "volume": 40, "muted": True, "icon": None}


def test_portable_le_reglage_va_a_l_ecran_integre_sans_attendre(monkeypatch):
    calls = []
    monkeypatch.setattr(pclevels, "_wmi", lambda value: calls.append(value) or (value if value is not None else 70))
    monkeypatch.setattr(pclevels, "_ddc", lambda value: None)
    monkeypatch.setattr(pclevels, "_known", None)
    monkeypatch.setattr(pclevels.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("attente inutile")))
    assert pclevels.brightness() == 70 and pclevels.brightness(30) == 30
    assert calls == [None, 30]


def test_fermer_une_fenetre_ne_touche_ni_le_bureau_ni_une_fenetre_inconnue(monkeypatch):
    sent = []
    monkeypatch.setattr(winapi.win32gui, "PostMessage", lambda *a: sent.append(a))
    monkeypatch.setattr(winapi, "window_exists", lambda h: h in (0, 5, 6))
    monkeypatch.setattr(winapi, "_is_app_window", lambda h: h == 5)
    assert [winapi.close_window(h) for h in (0, 6, 7, 5)] == [False, False, False, True]
    assert sent == [(5, winapi.win32con.WM_CLOSE, 0, 0)]
