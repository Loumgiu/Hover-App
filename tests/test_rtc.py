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
    tel.createDataChannel("b").on("message", recu.append)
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


def test_la_liaison_ne_s_effondre_pas_apres_des_pertes():
    """Réglage temps réel : fenêtre d'envoi gardée et reprise rapide, même quand un paquet sur dix disparaît."""
    import random
    from aiortc.rtcdtlstransport import RTCDtlsTransport
    vrai, de = RTCDtlsTransport._send_data, random.Random(3)

    async def scenario():
        tel, lien, recu = await _relier()

        async def abime(self, data):
            if de.random() >= 0.1:
                await vrai(self, data)
        try:
            RTCDtlsTransport._send_data = abime
            for i in range(120):
                lien.send(b"\x01" + bytes(6000))
                await asyncio.sleep(1 / 60)
            await asyncio.sleep(0.4)
            assert lien.dropped == 0 and len(recu) > 50            # ~6 images sur 10 arrivent entières (5 paquets chacune) ; sans réglage, la file se bloquait
            assert lien.pc.sctp._cwnd >= rtc.MIN_WINDOW and lien.pc.sctp._rto < 1
        finally:
            RTCDtlsTransport._send_data = vrai
            await tel.close(); await lien.close()
    asyncio.run(scenario())


def test_reglage_de_la_liaison_ouverture_et_fenetre_selon_le_trajet():
    from types import SimpleNamespace

    async def rien(): pass
    s = SimpleNamespace(_cwnd=3600, _rto=3.0, _srtt=0.02, _rttvar=0.005, _outbound_queue=[], _transmit=rien, _update_rto=lambda r: None)
    rtc.tune(s)
    assert s._rto == rtc.RTO_START < 1                             # une perte dès l'ouverture ne coûte plus 3 secondes
    s._update_rto(0.02); s._cwnd = 0
    asyncio.run(s._transmit())
    assert s._cwnd == rtc.MIN_WINDOW and s._rto == rtc.RTO_MIN     # trajet court : petites rafales, une 4G lente ne déborde pas
    for _ in range(3000): s._update_rto(0.2)
    s._cwnd = 0; asyncio.run(s._transmit())
    assert s._cwnd == 0.2 * rtc.MIN_RATE                                # trajet long : davantage en vol, sinon le débit s'écroule


def test_grosse_image_entiere_malgre_des_pertes():
    import random
    from aiortc.rtcdtlstransport import RTCDtlsTransport
    vrai, de = RTCDtlsTransport._send_data, random.Random(5)

    async def scenario():
        tel, lien, recu = await _relier()

        async def abime(self, data):
            if de.random() >= 0.05:
                await vrai(self, data)
        try:
            for _ in range(50):
                if lien.big is not None:
                    break
                await asyncio.sleep(0.05)
            RTCDtlsTransport._send_data = abime
            image = bytes(range(256)) * 700                      # 179 Ko : ~150 paquets, dont ~8 perdus
            assert lien.send_big(image) is True and lien.send_big(bytes(rtc.MAX_BIG + 1)) is False
            for _ in range(60):
                await asyncio.sleep(0.05)
                if recu:
                    break
            assert recu == [image]
        finally:
            RTCDtlsTransport._send_data = vrai
            await tel.close(); await lien.close()
    asyncio.run(scenario())


def test_la_vitesse_monte_quand_ca_passe_et_baisse_quand_le_trajet_s_allonge():
    p = rtc.Pace(); p.trip(0.04, 0.0); t = 0.0
    assert p.window() == 24_000
    for _ in range(10): t += 0.05; p.backlog(t)
    assert p.rate == rtc.MAX_RATE and p.window() > 200_000          # grosses images : passent en un ou deux allers-retours
    for _ in range(20): t += 0.06; p.trip(0.3, t); p.backlog(t)
    assert p.rate == rtc.MIN_RATE                                    # le réseau met en file : on lève le pied, sans remonter tant que ça dure


def test_liaison_rouverte_remplace_l_ancienne():
    """Après une coupure, le téléphone propose une nouvelle liaison : l'ancienne est fermée et les battements repartent de 1."""
    async def scenario():
        from aiortc import RTCPeerConnection, RTCSessionDescription
        tel, lien, _ = await _relier()
        ancienne = lien.pc
        lien.heard(500)
        tel2, recu = RTCPeerConnection(), []
        tel2.createDataChannel("v", ordered=False, maxRetransmits=0).on("message", recu.append)
        tel2.createDataChannel("b")
        await tel2.setLocalDescription(await tel2.createOffer())
        reponse = await lien.answer(tel2.localDescription.sdp)
        await tel2.setRemoteDescription(RTCSessionDescription(sdp=reponse, type="answer"))
        await asyncio.wait_for(lien.opened.wait(), 10)
        try:
            assert ancienne.connectionState == "closed" and lien.pc is not ancienne and lien.is_open
            lien.heard(1)
            assert lien.beat_n == 1 and lien.take_gaps() == []
            assert lien.send(b"\x01abc") is True
            await asyncio.sleep(0.4)
            assert recu == [b"\x01abc"]
        finally:
            await tel.close(); await tel2.close(); await lien.close()
    asyncio.run(scenario())
