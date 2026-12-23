"""Données de secours (correction d'erreurs Reed-Solomon) pour les images envoyées en UDP.

L'image est coupée en k morceaux d'un paquet chacun, suivis de m morceaux de secours : le téléphone reconstruit l'image dès qu'il a reçu
k morceaux, n'importe lesquels, sans rien redemander au PC. Les morceaux sont numérotés sans trou (« série ») : le téléphone sait donc
exactement combien de paquets se perdent en route, et si un silence du réseau était une perte ou un simple retard.
"""
import math
import struct

import numpy as np

HEAD = struct.Struct(">BIIBBBH")   # 9, numéro d'image, série, rang du morceau, k, m, longueur de l'image
MARK = 9                           # premier octet : distinct des images entières (0, 1, 2)
SIZE = 1150                        # octets utiles par morceau : avec l'en-tête, un seul paquet
MAX_SHARDS = 128


def _tables():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x <<= 1
        if x & 256:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    a = np.array(log)
    mul = np.array(exp, np.uint8)[a[:, None] + a[None, :]]
    mul[0, :] = mul[:, 0] = 0
    inv = [0] + [exp[255 - log[v]] for v in range(1, 256)]
    return mul, inv


MUL, INV = _tables()


def coef(i: int, j: int) -> int:
    """Matrice de Cauchy : n'importe quel choix de k morceaux permet de tout retrouver."""
    return INV[(128 + i) ^ j]


def parity_count(k: int, ratio: float) -> int:
    return min(MAX_SHARDS - k, max(1, math.ceil(k * ratio))) if ratio > 0 else 0


def split(data: bytes, ratio: float, serial: int) -> list[bytes]:
    """Morceaux à envoyer pour une image (dont les octets 1 à 4 sont le numéro)."""
    n, k = struct.unpack_from(">I", data, 1)[0], max(1, math.ceil(len(data) / SIZE))
    if k > MAX_SHARDS or len(data) > 0xFFFF:
        raise ValueError("image trop grosse")
    m = parity_count(k, ratio)
    size = SIZE if k > 1 else len(data)
    src = np.zeros((k, size), np.uint8)
    src.reshape(-1)[:len(data)] = np.frombuffer(data, np.uint8)
    out = [HEAD.pack(MARK, n, (serial + i) & 0xFFFFFFFF, i, k, m, len(data)) + data[i * size:(i + 1) * size] for i in range(k)]
    for i in range(m):
        row = np.zeros(size, np.uint8)
        for j in range(k):
            row ^= MUL[coef(i, j)][src[j]]
        out.append(HEAD.pack(MARK, n, (serial + k + i) & 0xFFFFFFFF, k + i, k, m, len(data)) + row.tobytes())
    return out
