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


@pytest.mark.parametrize("rate, canaux", [(48000, 2), (44100, 2), (48000, 6), (48000, 8), (48000, 1)])
def test_opus_paquets_de_10_ms_relisibles(rate, canaux):
    import av
    import numpy as np
    o, n = audio.Opus(rate, canaux), rate // 100
    t = np.arange(rate) / rate
    son = np.repeat((np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16)[:, None], canaux, 1)
    paquets = [p for i in range(0, rate, n) for p in o.encode(son[i:i + n].tobytes())]
    assert 95 <= len(paquets) <= 101 and sum(map(len, paquets)) < 25_000          # 1 s de son : ~16 Ko au lieu de 190
    dec = av.CodecContext.create("libopus", "r")
    dec.sample_rate, dec.layout = 48000, "stereo"
    sons = [f for p in paquets for f in dec.decode(av.Packet(p))]
    assert sum(f.samples for f in sons) >= 95 * 480
    assert np.abs(np.concatenate([f.to_ndarray().ravel() for f in sons]).astype(float)).max() > 0.05


def test_opus_et_son_brut_en_meme_temps(pc):
    import sys
    from types import ModuleType
    faux = ModuleType("pyaudiowpatch"); faux.paContinue = 0
    avant, sys.modules["pyaudiowpatch"] = sys.modules.get("pyaudiowpatch"), faux
    try:
        boucle = SimpleNamespace(call_soon_threadsafe=lambda f, *a: f(*a))
        bus, brut, comp = audio.Bus(), asyncio.Queue(), asyncio.Queue()
        assert "codec" not in bus.subscribe(boucle, brut)
        assert bus.subscribe(boucle, comp, True)["codec"] == "opus"
        for _ in range(10):
            bus._on_data(bytes(441 * 4), 441, None, 0)
        assert brut.qsize() == 10 and brut.get_nowait() == bytes(441 * 4)
        assert comp.qsize() >= 8 and len(comp.get_nowait()) < 400
        bus.unsubscribe(comp)
        assert not bus._opus_subs
        bus.unsubscribe(brut)
    finally:
        if avant is None:
            del sys.modules["pyaudiowpatch"]
        else:
            sys.modules["pyaudiowpatch"] = avant


def test_son_par_udp_le_paquet_precedent_voyage_en_double():
    import struct
    n = audio.Numbered(); envois = [n.pack(p) for p in (b"un", b"deux", b"trois")]
    num, taille = struct.unpack_from(">IH", envois[2])
    assert num == 3 and envois[2][6:6 + taille] == b"trois" and envois[2][6 + taille:] == b"deux"   # le 2e perdu se retrouve dans le 3e
    assert envois[0][6:] == b"un"
    assert n.pack(b"quatre", twin=False)[6:] == b"quatre"                                         # réseau chargé : pas de double


def test_son_par_sa_propre_liaison_udp_sans_accumuler(monkeypatch):
    import asyncio
    from app import rtc
    pytest.importorskip("aiortc")
    from aiortc import RTCPeerConnection, RTCSessionDescription

    async def scenario():
        tel, lien, recu = RTCPeerConnection(), rtc.RtcLink(), []
        assert lien.send_sound(b"x") is False                       # pas encore de liaison : le WebSocket s'en charge
        tel.createDataChannel("a", ordered=False, maxRetransmits=0).on("message", recu.append)
        await tel.setLocalDescription(await tel.createOffer())
        rep = await lien.answer(tel.localDescription.sdp)
        await tel.setRemoteDescription(RTCSessionDescription(sdp=rep, type="answer"))
        try:
            await asyncio.wait_for(lien.opened.wait(), 10)
            assert lien.send_sound(b"son") is True
            await asyncio.sleep(0.3)
            assert recu == [b"son"]
            monkeypatch.setattr(rtc, "MAX_SOUND", -1)
            assert lien.send_sound(b"vieux") is True and lien.dropped == 1   # réseau muet : jeté, pas mis en file
        finally:
            await tel.close(); await lien.close()
    asyncio.run(scenario())
