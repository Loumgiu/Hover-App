"""Flux vidéo : passage image nette -> vidéo -> image nette, retard du téléphone, encodeur."""
import queue
import struct
import time

import av
import numpy as np
import pytest

from app import video
from app.winapi import Rect


class FauxEcran:
    """Source d'images pilotée par le test."""
    def __init__(self): self.bouge, self.n, self.ferme = True, 0, False

    def grab(self, rect):
        if not self.bouge:
            return None
        self.n += 1
        img = np.zeros((121, 161, 4), np.uint8)   # dimensions impaires : la vidéo exige du pair
        img[:, (self.n * 4) % 150:][:, :10] = 255
        return img

    def close(self): self.ferme = True


@pytest.fixture
def flux(monkeypatch):
    monkeypatch.setattr(video.winapi, "get_rect", lambda h: Rect(0, 0, 161, 121))
    monkeypatch.setattr(video.winapi, "window_exists", lambda h: True)
    ouverts = []

    def creer(**kw):
        q, ecran = queue.Queue(), FauxEcran()
        s = video.Stream(1, q.put, 2000, 88, fps=100, source=ecran, **kw)
        ouverts.append(s)
        s.start()
        return s, q, ecran
    yield creer
    for s in ouverts:
        s.close()
        s.thread.join(3)
        assert not s.thread.is_alive() and s.source.ferme


def lire(s, q, duree, accuse=True):
    images, infos, fin = [], [], time.monotonic() + duree
    while time.monotonic() < fin:
        try:
            m = q.get(timeout=0.05)
        except queue.Empty:
            continue
        if isinstance(m, dict):
            infos.append(m)
        elif m is not None:
            kind, n = struct.unpack(">BI", m[:5])
            images.append((kind, n, m[5:]))
            if accuse:
                s.ack(n)
    return images, infos


def test_video_en_mouvement_puis_image_nette(flux):
    s, q, ecran = flux(v2=True, video=True)
    images, infos = lire(s, q, 1.5)
    ecran.bouge = False
    fin, _ = lire(s, q, 0.8)
    kinds = [k for k, _, _ in images]
    assert kinds[0] == video.JPEG and kinds.count(video.KEY) == 1 and kinds.count(video.DELTA) > 20
    assert [n for _, n, _ in images + fin] == list(range(1, len(images + fin) + 1))
    assert fin[-1][0] == video.JPEG and fin[-1][2][:2] == b"\xff\xd8"          # le calme revenu, l'image nette remplace la vidéo
    assert {"type": "geometry", "width": 160, "height": 120} in infos
    assert next(i for i in infos if i["type"] == "codec")["codec"].startswith("avc1.")
    dec = av.CodecContext.create("h264", "r")
    assert sum(len(dec.decode(av.Packet(d))) for k, _, d in images if k) >= kinds.count(video.DELTA) - 1


def test_sans_decodeur_des_images(flux):
    s, q, _ = flux(v2=True, video=False)
    images, _ = lire(s, q, 0.5)
    assert len(images) > 10 and {k for k, _, _ in images} == {video.JPEG}


def test_telephone_en_retard_pas_d_accumulation(flux):
    s, q, _ = flux(v2=True, video=True)
    images, _ = lire(s, q, 0.5, accuse=False)
    assert len(images) == video.MAX_PENDING


def test_nouvelle_image_cle_a_la_demande(flux):
    s, q, _ = flux(v2=True, video=True)
    lire(s, q, 0.8)
    s.key()
    images, _ = lire(s, q, 0.8)
    assert [k for k, _, _ in images].count(video.KEY) == 1


def test_encodeur_du_processeur():
    """PC sans carte NVIDIA : chaque image entrée ressort aussitôt."""
    enc, dec = video.H264(160, 120, True, 60, names=("libx264",)), av.CodecContext.create("h264", "r")
    sorties = [enc.encode(np.full((120, 160, 4), i * 20, np.uint8)) for i in range(5)]
    assert [k for _, k in sorties] == [True, False, False, False, False] and all(d for d, _ in sorties)
    assert video.codec_string(sorties[0][0]).startswith("avc1.")
    assert sum(len(dec.decode(av.Packet(d))) for d, _ in sorties) >= 4


def test_comparaison_ignore_le_quatrieme_octet():
    a, b = np.zeros((2, 2, 4), np.uint8), np.zeros((2, 2, 4), np.uint8)
    b[..., 3] = 255
    assert video.same_picture(a, b)
    b[0, 0, 1] = 1
    assert not video.same_picture(a, b) and not video.same_picture(None, b)
