"""Données de secours : l'image doit être retrouvée à l'identique avec n'importe quels k morceaux."""
import random
import struct
import time

import pytest

from app import fec, rtc


def rebatir(morceaux):
    """Décodage de référence, écrit autrement que l'encodeur (élimination de Gauss)."""
    mul, tetes = fec.MUL, [fec.HEAD.unpack_from(p) for p in morceaux]
    k, longueur = tetes[0][4], tetes[0][6]
    taille = max(len(p) for p in morceaux) - fec.HEAD.size
    lignes = []
    for t, p in list(zip(tetes, morceaux))[:k]:
        r = t[3]
        c = [int(j == r) for j in range(k)] if r < k else [fec.coef(r - k, j) for j in range(k)]
        lignes.append([c, bytearray(p[fec.HEAD.size:].ljust(taille, b"\0"))])
    for col in range(k):
        piv = next(i for i in range(col, k) if lignes[i][0][col])
        lignes[col], lignes[piv] = lignes[piv], lignes[col]
        f = fec.INV[lignes[col][0][col]]
        lignes[col] = [[int(mul[f][v]) for v in lignes[col][0]], bytearray(mul[f][list(lignes[col][1])].tobytes())]
        for i in range(k):
            f = lignes[i][0][col]
            if i != col and f:
                lignes[i] = [[a ^ int(mul[f][b]) for a, b in zip(lignes[i][0], lignes[col][0])], bytearray(a ^ int(b) for a, b in zip(lignes[i][1], mul[f][list(lignes[col][1])]))]
    return b"".join(bytes(l[1]) for l in lignes)[:longueur]


@pytest.mark.parametrize("taille", [9, 700, 1150, 1151, 9000, 30000])
def test_image_retrouvee_malgre_les_pertes(taille):
    de = random.Random(taille)
    image = struct.pack(">BI", 1, 77) + de.randbytes(taille - 5)
    morceaux = fec.split(image, 0.3, 1000)
    k = fec.HEAD.unpack_from(morceaux[0])[4]
    assert len(morceaux) > k and [fec.HEAD.unpack_from(p)[2] for p in morceaux] == list(range(1000, 1000 + len(morceaux)))
    assert all(len(p) <= 1200 for p in morceaux)              # un morceau = un paquet
    for _ in range(4):
        assert rebatir(de.sample(morceaux, k)) == image


def test_la_part_de_secours_suit_les_pertes_et_reste_rapide():
    lien = rtc.RtcLink()
    lien.losses(95, 5); assert lien.spare == rtc.SPARE_MAX
    lien.losses(197, 3); assert rtc.SPARE_MIN < lien.spare < rtc.SPARE_MAX or lien.spare == pytest.approx(rtc.SPARE_MAX * 0.9)
    for _ in range(30): lien.losses(200, 0)
    assert lien.spare == rtc.SPARE_MIN
    image, t = struct.pack(">BI", 1, 1) + bytes(12_000), time.perf_counter()
    for _ in range(50): fec.split(image, 0.2, 0)
    assert (time.perf_counter() - t) / 50 < 0.004             # image courante : bien moins qu'un intervalle à 120 images/s
