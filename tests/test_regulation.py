"""Régulation automatique : descendre vite quand le réseau ne suit pas, remonter lentement, ne jamais osciller."""
import pytest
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


def test_accroc_isole_on_retrouve_d_un_coup_le_niveau_d_avant():
    r = Regulator("auto")
    for t in range(1, 7): sec(r, t, late=0.9, transit=3000)       # coupure de plusieurs secondes : deux crans de moins
    assert r.level >= 2
    t = 6
    while r.level: t += 1; sec(r, t); assert t < 16                # moins de 10 s après, qualité d'origine (avant : plus de 15 s)
    for t in range(t + 1, t + 9): sec(r, t, late=0.9)              # mais si ça ne tient pas, on remonte prudemment, un cran à la fois
    bas = r.level
    assert bas >= 2 and r.back is None
    while r.level == bas: t += 1; sec(r, t); assert t < 60
    assert r.level == bas - 1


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
        fin, accuse, niveaux = time.monotonic() + 5.5, 0, []
        while time.monotonic() < fin:                  # le téléphone répond, mais quatre fois par seconde seulement : retard permanent
            if time.monotonic() > accuse:
                accuse = time.monotonic() + 0.25; s.ack(s.acked + 2)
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
    s.regulator.level = 0; s.seq = 1; s.ack(1)
    s.reg_prev, s.reg_at = 0.0, 0.0
    s.late_acc = 5.0                                       # le téléphone a fait attendre presque tout le temps
    s._regulate(1.0)
    assert s.regulator.level == 1 and 3_000_000 < s.rate_cap < 4_000_000      # 70 % de ce qui est réellement passé
    assert (video.MOTION_COUNT + 1) / 12 > video.MOTION_SPAN                    # à 12 images/s la fenêtre de détection s'élargit


def test_une_coupure_franche_ne_baisse_pas_la_qualite():
    neuf = Regulator("auto")
    assert neuf.update(1, 1.0, None, 3, heard=False) == (1, "réseau trop lent")      # à l'ouverture, on ne sait rien du réseau : on allège tout de suite
    r = Regulator("auto"); r.proven = 3
    for t in (1, 2, 3): assert r.update(t, 1.0, None, 3, heard=False) is None        # plus aucune réponse pendant 3 s
    assert r.update(4, 0.5, 2500, 20) is None and r.update(5, 0.0, 900, 24) is None   # retour : le retard se résorbe
    for t in range(6, 12): assert r.update(t, 0.0, 30, 24) is None
    assert r.level == 0
    for t in range(12, 20): r.update(t, 1.0, None, 3, heard=False)                    # silence qui s'éternise : on allège quand même
    assert r.level >= 1


def test_reponses_hachees_deux_secondes_de_suite_c_est_un_reseau_lent():
    r = Regulator("auto"); r.proven = 3
    assert r.update(1, 0.5, None, 9, heard=None) is None                 # peut-être une coupure qui commence
    for t in (2, 3): r.update(t, 0.8, None, 9, heard=None)
    assert r.level == 1


def test_les_remontees_qui_tiennent_s_accelerent():
    r = Regulator("auto"); r.level, r.up_after = 4, 10
    t, a = 0, []
    while r.level and t < 80:
        t += 1
        if sec(r, t): a.append(t)
    assert r.level == 0 and a[-1] <= 36 and a[-1] - a[-2] < a[0] + 1


def test_coupure_commencee_juste_apres_une_reponse():
    s = video.Stream(1, lambda m: None, 1600, 88, fps=100, v2=True, video=True, source=type("E", (), {"grab": lambda self, r: None, "close": lambda self: None})())
    s.reg_prev, s.reg_at, s.late_acc, s.seq, s.acked = 0.0, 0.0, 0.9, 9, 5
    s.regulator.proven = 3
    s.acked_at = time.perf_counter() - 0.9                  # une réponse au début de la seconde, puis plus rien
    s._regulate(1.0)
    assert s.regulator.level == 0 and s.regulator.silent == 1


def test_reponses_en_retard_on_continue_a_mi_debit():
    s = video.Stream(1, lambda m: None, 1600, 88, fps=100, v2=True, video=True, source=type("E", (), {"grab": lambda self, r: None, "close": lambda self: None})())
    s.lossy, s.flow, s.last_size = (lambda: True), 100_000.0, 4_000
    assert s._blind(0.17) == pytest.approx(0.08)                        # 4 Ko à 50 Ko/s
    s.flow = 10_000.0; assert s._blind(0.17) == 0.17                    # réseau très lent : comme avant
    s.flow = 1e9; assert s._blind(0.17) == 0.01                         # jamais plus vite que la cadence
    s.acked_at -= 3; assert s._blind(0.17) == 0.17                      # muet depuis trop longtemps
    s.acked_at += 3; s.heavy.append((1, 150_000)); assert s._blind(0.17) == 0.17
