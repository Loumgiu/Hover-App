"""Flux vidéo : passage image nette -> vidéo -> image nette, retard du téléphone, encodeur."""
import queue
import struct
import time

import av
import numpy as np
import pytest

from app import video
from app.telemetry import now_ms  # noqa
from app.winapi import Rect


class FauxEcran:
    """Source d'images pilotée par le test."""
    def __init__(self): self.bouge, self.n, self.ferme, self.petit = True, 0, False, False

    def grab(self, rect):
        if not self.bouge:
            return None
        self.n += 1
        img = np.zeros((121, 161, 4), np.uint8)   # dimensions impaires : la vidéo exige du pair
        if self.petit:                            # petit indicateur qui tourne : 0,2 % de l'image
            img[:6, (self.n % 4) * 6:][:, :6] = 255
            return img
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
    assert len(images) == s.max_pending()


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


def test_chaque_image_envoyee_est_mesuree(flux):
    s, q, _ = flux(v2=True, video=True)
    images, _ = lire(s, q, 0.6)
    t = s.telemetry
    assert t.n_sent == len(images) and len(t.sent) == len(images)
    cap, enc, envoi, taille, _ = t.sent[images[3][1]]
    assert cap <= enc <= envoi and taille > 0
    # le téléphone renvoie ses temps : les étages se calculent, sans écart d'horloge incohérent
    t.clock.update(0, 10)
    base = now_ms()
    t.frames_shown([[n, base, base + 3, base + 5] for _, n, _ in images[:5]])
    snap = t.snapshot()
    assert snap["dec"] == 5 and snap["enc"] is not None and snap["kbps"] > 0
    assert any("encodeur" in e for e in t.events)
    assert s.info()["encoder"] in ("h264_nvenc", "libx264")


def test_bilan_ecrit_a_la_fin(flux, caplog):
    import logging
    s, q, _ = flux(v2=True, video=True)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        lire(s, q, 0.4)
        s.close()
        s.thread.join(3)
    assert any("[bilan]" in r.getMessage() and "duree" in r.getMessage() for r in caplog.records)


def test_pc_verrouille_ou_programme_en_administrateur_annonces(flux, monkeypatch):
    etat = {"locked": False, "admin": False}
    monkeypatch.setattr(video.winapi, "session_locked", lambda: etat["locked"])
    monkeypatch.setattr(video.winapi, "blocks_input", lambda h: etat["admin"])
    s, q, _ = flux(v2=True, video=False)
    _, infos = lire(s, q, 0.3)
    assert not [i for i in infos if i["type"] == "state"]            # rien d'anormal : rien d'annoncé
    etat["admin"] = True
    s.state_at = 0
    _, infos = lire(s, q, 0.3)
    assert {"type": "state", "state": "admin"} in infos
    etat["locked"] = True
    s.state_at = 0
    _, infos = lire(s, q, 0.3)
    assert {"type": "state", "state": "locked"} in infos
    etat["locked"] = etat["admin"] = False
    s.state_at = 0
    _, infos = lire(s, q, 0.3)
    assert {"type": "state", "state": None} in infos


def test_detection_reelle_sans_erreur(racine_tk):
    from app import winapi
    assert winapi.session_locked() is False                            # le test tourne dans une session ouverte
    import tkinter as tk
    import win32gui
    root = tk.Toplevel(racine_tk); root.update()
    try:
        assert winapi.blocks_input(win32gui.GetParent(root.winfo_id())) is False   # un programme de même niveau que Hover
        assert winapi.blocks_input(0) in (True, False)                              # numéro invalide : pas d'exception
    finally:
        root.destroy()


def test_taille_reelle_et_forme_du_pointeur_annoncees(flux, monkeypatch):
    monkeypatch.setattr(video.winapi, "cursor_pos", lambda: (50, 40))
    monkeypatch.setattr(video.winapi, "cursor_shape", lambda: "ibeam")
    s, q, _ = flux(v2=True, video=False)
    _, infos = lire(s, q, 0.4)
    assert {"type": "win", "w": 161, "h": 121} in infos
    curseur = [i for i in infos if i["type"] == "cursor"]
    assert curseur and curseur[0]["shape"] == "ibeam" and round(curseur[0]["x"], 3) == round(50 / 161, 3)


def test_forme_du_pointeur_windows_connue():
    from app import winapi
    assert winapi.cursor_shape() in {"arrow", "ibeam", "hand", "wait", "sizewe", "sizens", "sizenwse", "sizenesw", "sizeall", "cross", "no", "hidden"}


def test_fenetre_reduite_annoncee_puis_reprise_sans_quitter_la_vue(flux, monkeypatch):
    rect = {"r": Rect(0, 0, 161, 121)}
    monkeypatch.setattr(video.winapi, "get_rect", lambda h: rect["r"])
    s, q, _ = flux(v2=True, video=False)
    lire(s, q, 0.3)
    rect["r"] = None                                   # réduite sur le PC
    _, infos = lire(s, q, 0.6)
    assert {"type": "state", "state": "minimized"} in infos and not [i for i in infos if i["type"] in ("minimized", "closed")]
    rect["r"] = Rect(0, 0, 161, 121)                   # rouverte
    images, infos = lire(s, q, 0.6)
    assert {"type": "state", "state": None} in infos and images


def test_image_toute_noire_signalee_apres_un_moment(flux, monkeypatch):
    monkeypatch.setattr(video, "BLACK_AFTER", 0.3)
    s, q, ecran = flux(v2=True, video=False)
    noir = np.zeros((121, 161, 4), np.uint8)
    ecran.grab = lambda rect: noir.copy() if ecran.bouge else None
    _, infos = lire(s, q, 0.4)
    assert {"type": "state", "state": "black"} not in infos     # trop tôt : une image noire passagère ne dit rien
    s.state_at = 0
    _, infos = lire(s, q, 0.6)
    assert {"type": "state", "state": "black"} in infos
    ecran.grab = lambda rect: np.full((121, 161, 4), 90, np.uint8)
    s.state_at = 0
    _, infos = lire(s, q, 1.6)
    assert {"type": "state", "state": None} in infos


def test_petite_animation_isolee_ne_declenche_pas_la_video_et_reste_nette(flux):
    s, q, ecran = flux(v2=True, video=True)
    ecran.petit = True                                  # indicateur de chargement : ~100 changements par seconde sur 0,2 % de l'image
    images, infos = lire(s, q, 1.6)
    kinds = [k for k, _, _ in images]
    assert kinds and set(kinds) == {video.JPEG}         # jamais de vidéo floue pour un petit élément
    assert len(kinds) <= 1.6 / video.SMALL_EVERY + 3    # et pas plus de ~4 images nettes par seconde


def test_pause_breve_en_plein_mouvement_ne_fait_pas_clignoter_video_et_net(flux, monkeypatch):
    monkeypatch.setattr(video, "SETTLE", 5.0)           # le test ne regarde que le passage vidéo <-> net pendant la pause
    s, q, ecran = flux(v2=True, video=True)
    lire(s, q, 0.8)                                     # mouvement soutenu
    ecran.bouge = False; lire(s, q, 0.2)                # pause brève...
    ecran.bouge = True
    images, _ = lire(s, q, 0.3)                         # ...puis ça repart : toujours de la vidéo, pas de JPEG net entre-temps
    assert images and all(k in (video.DELTA, video.KEY) for k, _, _ in images)


def test_surface_modifiee():
    a = np.zeros((121, 161, 4), np.uint8)
    b = a.copy(); b[:60] = 255
    assert video.changed_fraction(a, a.copy()) == 0
    assert 0.45 < video.changed_fraction(a, b) < 0.6
    assert video.changed_fraction(None, a) == 1.0


def test_encodeur_inconnu_ou_absent_retombe_sur_le_suivant():
    img = np.zeros((120, 160, 4), np.uint8)
    # AMD et Intel ne sont pas présents sur ce PC : l'ouverture échoue, on passe au processeur sans erreur
    enc = video.H264(160, 120, False, 30, names=("h264_amf", "h264_qsv", "libx264"))
    assert enc.name in ("h264_amf", "h264_qsv", "libx264")
    data, key = enc.encode(img)
    assert key or data is not None
    with pytest.raises(RuntimeError):
        video.H264(160, 120, False, 30, names=("encodeur_inexistant",))
    assert video.H264(160, 120, False, 30).name in ("h264_nvenc", "h264_amf", "h264_qsv", "libx264")


def test_av1_demande_annonce_son_codec_et_envoie_des_images(flux):
    try:
        video.H264(160, 120, False, 30, codec="av1")
    except RuntimeError:
        pytest.skip("pas d'encodeur AV1 sur ce PC")
    s, q, _ = flux(v2=True, video=True, av1=True)
    images, infos = lire(s, q, 1.5)
    assert {"type": "codec", "codec": video.AV1_CODEC} in infos
    assert [k for k, _, _ in images if k in (video.KEY, video.DELTA)] and s.info()["encoder"].startswith("av1")


def test_av1_impossible_retombe_sur_h264_sans_couper_la_video(flux, monkeypatch):
    reel = video.H264

    def faux(*a, codec="h264", **k):
        if codec == "av1":
            raise RuntimeError("pas d'AV1")
        return reel(*a, codec=codec, **k)
    monkeypatch.setattr(video, "H264", faux)
    s, q, _ = flux(v2=True, video=True, av1=True)
    images, infos = lire(s, q, 1.5)
    assert any(i["type"] == "codec" and i["codec"].startswith("avc1") for i in infos)
    assert [k for k, _, _ in images if k in (video.KEY, video.DELTA)] and any("AV1 indisponible" in e for e in s.telemetry.events)


def test_h265_demande_annonce_son_codec_et_envoie_des_images(flux):
    try:
        video.H264(160, 120, False, 30, codec="hevc")
    except RuntimeError:
        pytest.skip("pas d'encodeur H.265 sur ce PC")
    s, q, _ = flux(v2=True, video=True, hevc=True)
    images, infos = lire(s, q, 1.5)
    assert {"type": "codec", "codec": video.HEVC_CODEC} in infos
    assert [k for k, _, _ in images if k in (video.KEY, video.DELTA)] and s.info()["encoder"].startswith("hevc")


def test_h265_impossible_retombe_sur_h264_sans_couper_la_video(flux, monkeypatch):
    reel = video.H264

    def faux(*a, codec="h264", **k):
        if codec == "hevc":
            raise RuntimeError("pas de H.265")
        return reel(*a, codec=codec, **k)
    monkeypatch.setattr(video, "H264", faux)
    s, q, _ = flux(v2=True, video=True, hevc=True)
    images, infos = lire(s, q, 1.5)
    assert any(i["type"] == "codec" and i["codec"].startswith("avc1") for i in infos)
    assert any("H.265 indisponible" in e for e in s.telemetry.events)


def test_fenetre_d_images_en_vol_suit_la_cadence(flux):
    s, _, _ = flux(v2=True, video=True)
    s.fps = 30
    assert s.max_pending() == video.MAX_PENDING
    s.fps = 120
    assert s.max_pending() == 12   # 120 i/s × (70 ms + aller-retour supposé de 30 ms)


def test_horloge_precise_pour_tenir_120_images_par_seconde():
    """time.monotonic() avance par pas de 15,6 ms sous Windows : impossible d'y caler 8,3 ms. Le flux doit utiliser perf_counter."""
    import inspect
    assert "time.monotonic()" not in inspect.getsource(video)


def test_en_tete_avec_instant_de_capture_pour_lisser_la_lecture(flux):
    s, q, _ = flux(v2=True, video=True, ts=True)
    brut = []
    fin = time.monotonic() + 1.0
    while time.monotonic() < fin:
        try:
            m = q.get(timeout=0.05)
        except queue.Empty:
            continue
        if isinstance(m, (bytes, bytearray)):
            brut.append(m)
            s.ack(struct.unpack(">I", m[1:5])[0])
    assert brut
    kind, n, tc = struct.unpack(">BII", brut[0][:9])
    assert kind in (video.JPEG, video.DELTA, video.KEY) and n == 1 and 0 < tc < 2 ** 32


def test_bruit_de_capture_n_est_pas_un_changement():
    a = np.full((100, 200, 4), 120, np.uint8)
    b = a.copy(); b[::3, ::5, :3] += 1                       # bruit de ±1 partout
    assert not video.real_change(a, b)
    c = a.copy(); c[10:40, 20:80, :3] = 200                   # vrai changement
    assert video.real_change(a, c)
    assert video.real_change(None, a) and video.real_change(a, a[:50])
