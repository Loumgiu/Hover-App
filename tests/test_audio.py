import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import audio
from app.main import app


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """Faux haut-parleurs : aucun son réel coupé pendant les tests, aucune carte son ouverte."""
    monkeypatch.setattr(audio, "STATE_FILE", tmp_path / "mute.json")
    etat = SimpleNamespace(mute=0)
    vol = SimpleNamespace(GetMute=lambda: etat.mute, SetMute=lambda v, _ctx: setattr(etat, "mute", v))
    monkeypatch.setattr(audio, "_volume", lambda: vol)
    monkeypatch.setattr(audio.Bus, "_start", lambda self: setattr(self, "format", {"type": "format", "rate": 44100, "channels": 2}))
    monkeypatch.setattr(audio.Bus, "_stop", lambda self: setattr(self, "format", None))
    return etat


def test_le_pc_se_tait_pendant_l_ecoute_puis_retrouve_son_son(pc):
    bus = audio.Bus()
    q = asyncio.Queue()
    assert bus.subscribe(None, q)["rate"] == 44100 and pc.mute == 1 and audio.STATE_FILE.exists()
    bus.unsubscribe(q)
    assert pc.mute == 0 and not audio.STATE_FILE.exists()


def test_deux_telephones_une_seule_coupure(pc):
    bus = audio.Bus()
    a, b = asyncio.Queue(), asyncio.Queue()
    bus.subscribe(None, a)
    bus.subscribe(None, b)
    bus.unsubscribe(a)
    assert pc.mute == 1                      # le second écoute encore
    bus.unsubscribe(b)
    assert pc.mute == 0


def test_son_deja_coupe_par_l_utilisateur_reste_coupe(pc):
    pc.mute = 1
    bus = audio.Bus()
    q = asyncio.Queue()
    bus.subscribe(None, q)
    bus.unsubscribe(q)
    assert pc.mute == 1 and not audio.STATE_FILE.exists()   # rien à remettre : c'était voulu


def test_restauration_apres_arret_brutal(pc):
    audio.STATE_FILE.write_text("{}", encoding="utf-8")
    pc.mute = 1
    audio.restore_pc()
    assert pc.mute == 0 and not audio.STATE_FILE.exists()


def test_file_pleine_jette_le_plus_ancien():
    q = asyncio.Queue(maxsize=2)
    for i in (b"1", b"2", b"3"):
        audio.Bus._push(q, i)
    assert [q.get_nowait(), q.get_nowait()] == [b"2", b"3"]


def test_ws_audio_exige_le_jeton():
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/wsaudio"):
            pass
