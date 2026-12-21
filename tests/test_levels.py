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
    state = tmp_path / "mute"
    monkeypatch.setattr(audio, "STATE_FILE", state)
    state.write_text("{}")                       # le téléphone écoute : Hover a coupé le son
    out = pclevels.apply({"volume": 250, "brightness": -5, "muted": False})
    assert calls == [("volume", 1.0), ("lum", 0)]
    assert out == {"volume": 50, "muted": True, "listening": True, "brightness": None}
