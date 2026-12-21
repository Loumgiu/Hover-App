"""Régulation automatique : descendre vite quand le réseau ne suit pas, remonter lentement, ne jamais osciller."""
import queue
import struct
import time

import numpy as np

from app import regulation, video
from app.regulation import Regulator
from app.winapi import Rect


def sec(r, t, late=0.0, transit=20, sent=30):
    return r.update(t, late, transit, sent)


def test_descend_apres_deux_secondes_de_retard_puis_remonte_lentement():
    r = Regulator("auto")
    assert sec(r, 1, late=0.6) is None                 # une seule mauvaise seconde : on attend
    assert sec(r, 2, late=0.6) == (1, "réseau trop lent")
    t = 2
    for _ in range(6):                                  # 2,5 s de calme après le changement (non jugées) puis 4 bonnes secondes : pas encore
        t += 1
        assert sec(r, t) is None
    t += 1
    assert sec(r, t) == (0, "réseau rétabli")           # 5e bonne seconde : on remonte d'un cran


def test_remonte_puis_redescend_vite_ralentit_les_remontees():
    r = Regulator("auto")
    for t in (1, 2): sec(r, t, late=0.6)
    for t in range(3, 10): sec(r, t)
    assert r.level == 0 and r.up_after == 5
    for t in (10, 11, 12, 13): sec(r, t, late=0.6)     # ça ne tient pas (les 2,5 premières secondes après le changement ne comptent pas)
    assert r.level == 1 and r.up_after == 10


def test_ne_depasse_jamais_les_bornes_du_profil():
    r = Regulator("auto")
    for t in range(1, 40): sec(r, t, late=0.9)
    assert r.level == len(regulation.LEVELS) - 1
    e = Regulator("eco")
    assert e.level == 2
    for t in range(1, 60): sec(e, t)
    assert e.level == 2                                 # économie : jamais plus fin que le niveau 2
    m = Regulator("max")
    for t in range(1, 20): sec(m, t, late=0.9)
    assert m.level == 0                                 # aucune régulation


def test_delai_reseau_eleve_declenche_aussi_et_ecran_calme_ne_conclut_rien():
    r = Regulator("auto")
    sec(r, 1, transit=300); assert sec(r, 2, transit=300) == (1, "délai réseau élevé")
    c = Regulator("auto")
    for t in range(1, 30): assert sec(c, t, late=0.1, transit=400, sent=1) is None   # presque rien envoyé et pas de blocage : mesure sans valeur


def test_le_flux_allege_ses_images_quand_le_telephone_ne_suit_pas(monkeypatch):
    monkeypatch.setattr(video.winapi, "get_rect", lambda h: Rect(0, 0, 161, 121))
    monkeypatch.setattr(video.winapi, "window_exists", lambda h: True)

    class Ecran:
        n = 0
        def grab(self, rect):
            Ecran.n += 1
            img = np.zeros((121, 161, 4), np.uint8); img[:, (Ecran.n * 4) % 150:][:, :10] = 255
            return img
        def close(self): pass
    q = queue.Queue()
    s = video.Stream(1, q.put, 1600, 88, fps=100, v2=True, video=False, source=Ecran())
    s.start()
    try:
        fin, vus, niveaux = time.monotonic() + 5.5, 0, []
        while time.monotonic() < fin:                  # le téléphone n'accuse jamais réception : retard permanent
            try: m = q.get(timeout=0.05)
            except queue.Empty: continue
            if isinstance(m, dict) and m["type"] == "quality": niveaux.append(m["level"])
        assert niveaux and niveaux[0] == 1 and s.regulator.level >= 1
        assert s.fps < 100 and s.quality < 88 and s.still_quality == 88   # le texte net au repos garde sa qualité
        assert s.info()["regul"]["level"] == s.regulator.level
    finally:
        s.close(); s.thread.join(3)


def test_profil_economie_demarre_deja_leger():
    s = video.Stream(1, lambda m: None, 1600, 88, fps=100, v2=True, profile="eco")
    s.apply_level(2, "profil économie")
    assert s.width_scale == 1.0 and s.fps == 30 and s.quality == 78 and s.rate_scale == 0.5 and s.still_quality == 88


def test_l_image_est_preparee_a_la_taille_d_affichage_du_telephone():
    s = video.Stream(1, lambda m: None, 2000, 88, fps=100, v2=True)
    img = np.zeros((1080, 1920, 4), np.uint8)
    assert s.out_size(img) == (1920, 1080)            # pas de largeur demandée : comme avant (dans la limite du réglage)
    s.set_view(1080)
    assert s.out_size(img) == (1080, 608) and s.need_key
    s.set_view(1076)                                   # écran de 360 px CSS x 3 : 1 pixel d'image pour 1 pixel d'écran
    assert s.out_size(img)[0] == 1076 & ~1
    s.set_view(3800)                                   # zoom x4 : plafonné au réglage (+30 % pour le zoom)
    assert s.out_size(img)[0] == 1920                  # jamais plus que la fenêtre elle-même


def test_debit_plafonne_sur_ce_que_le_reseau_a_ecoule_et_mouvement_detecte_a_basse_cadence():
    s = video.Stream(1, lambda m: None, 1600, 88, fps=100, v2=True, video=True, source=type("E", (), {"grab": lambda self, r: None, "close": lambda self: None})())
    s.telemetry.snapshot = lambda: {"kbps": 5000, "transit": 40}
    s.regulator.level = 0
    s.reg_prev, s.reg_at = 0.0, 0.0
    s.late_acc = 5.0                                       # le téléphone a fait attendre presque tout le temps
    s._regulate(1.0)
    assert s.regulator.level == 1 and 3_000_000 < s.rate_cap < 4_000_000      # 70 % de ce qui est réellement passé
    assert (video.MOTION_COUNT + 1) / 12 > video.MOTION_SPAN                    # à 12 images/s la fenêtre de détection s'élargit
