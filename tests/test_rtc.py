import asyncio

import pytest

from app import rtc

pytest.importorskip("aiortc")


async def _relier():
    """Un faux téléphone (aiortc) propose, le PC (RtcLink) répond ; renvoie (lien, canal du téléphone, images reçues)."""
    from aiortc import RTCPeerConnection, RTCSessionDescription
    tel, lien, recu = RTCPeerConnection(), rtc.RtcLink(), []
    canal = tel.createDataChannel("v", ordered=False, maxRetransmits=0)
    canal.on("message", recu.append)
    await tel.setLocalDescription(await tel.createOffer())
    reponse = await lien.answer(tel.localDescription.sdp)
    await tel.setRemoteDescription(RTCSessionDescription(sdp=reponse, type="answer"))
    await asyncio.wait_for(lien.opened.wait(), 10)
    return tel, lien, recu


def test_images_legeres_par_udp_grosses_par_websocket():
    async def scenario():
        tel, lien, recu = await _relier()
        try:
            assert lien.is_open
            assert lien.send(b"\x01" + b"x" * 2000) is True
            assert lien.send(b"\x02" + b"y" * (rtc.MAX_UDP + 1)) is False      # trop grosse : le WebSocket s'en charge
            await asyncio.sleep(0.5)
            assert len(recu) == 1 and len(recu[0]) == 2001
            assert lien.info()["sent"] == 1
        finally:
            await tel.close(); await lien.close()
    asyncio.run(scenario())


def test_perte_simulee_et_retard_jettent_sans_bloquer(monkeypatch):
    async def scenario():
        tel, lien, recu = await _relier()
        try:
            monkeypatch.setattr(rtc, "TEST_LOSS", 1.0)
            assert lien.send(b"\x01abc") is True and lien.info()["dropped"] == 1     # « perdue » : l'appelant n'a rien d'autre à faire
            monkeypatch.setattr(rtc, "TEST_LOSS", 0.0)
            monkeypatch.setattr(rtc, "MAX_BUFFERED", -1)
            assert lien.send(b"\x01abc") is True and lien.info()["dropped"] == 2     # file d'attente pleine : jetée
            await asyncio.sleep(0.3)
            assert recu == []
        finally:
            await tel.close(); await lien.close()
    asyncio.run(scenario())


def test_sans_liaison_tout_passe_par_le_websocket():
    lien = rtc.RtcLink()
    assert lien.send(b"\x01abc") is False and lien.info() == {"on": False, "sent": 0, "dropped": 0}
