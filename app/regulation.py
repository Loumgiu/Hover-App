"""Régulation automatique de la qualité : si le réseau n'arrive pas à suivre, on envoie moins d'images, plus petites ; s'il va mieux, on remonte doucement.

Aucun réglage n'est fait à l'aveugle : on ne regarde qu'une chose, « le téléphone a-t-il du mal à suivre ? » (accusés de réception en retard,
délai réseau élevé). On descend vite (2 s) pour ne jamais laisser le retard s'accumuler, on remonte lentement (8 s) pour ne pas osciller.
"""
from collections import namedtuple

Level = namedtuple("Level", "fps width quality rate")   # fps : plafond (None = celui demandé) ; width : part de la largeur ; quality : écart de qualité JPEG ; rate : part du débit vidéo

LEVELS = [
    Level(None, 1.00, 0, 1.00),
    Level(60, 1.00, 0, 0.60),    # niveaux 0 à 2 : la taille de l'image ne change pas (le texte reste net) ; on joue sur la cadence et le débit de la vidéo
    Level(30, 1.00, -10, 0.50),
    Level(24, 0.85, -20, 0.30),
    Level(15, 0.70, -30, 0.20),
]
PROFILES = {"auto": (0, len(LEVELS) - 1), "eco": (2, len(LEVELS) - 1), "max": (0, 0)}   # niveau le plus fin, niveau le plus léger

BAD_LATE, GOOD_LATE = 0.25, 0.05     # part du temps où le téléphone nous fait attendre
BAD_TRANSIT, GOOD_TRANSIT = 150, 80  # ms de délai réseau
DOWN_AFTER, UP_AFTER, UP_MAX = 2, 5, 20   # secondes de mauvais / bon temps avant de changer de niveau
SETTLE = 2.5                         # secondes d'attente après un changement de niveau avant de juger le suivant
MIN_ACTIVE = 5                       # images envoyées dans la seconde pour que la mesure compte (écran calme : on ne conclut rien)


class Regulator:
    def __init__(self, profile: str = "auto"):
        self.profile = profile if profile in PROFILES else "auto"
        self.lo, self.hi = PROFILES[self.profile]
        self.level = self.lo
        self.bad = self.good = 0
        self.up_after, self.changed_at, self.up_at = UP_AFTER, -1e9, -1e9

    def update(self, now: float, late: float, transit: float | None, sent: int) -> tuple[int, str] | None:
        """Appelée chaque seconde. Renvoie (nouveau niveau, raison) si le niveau change."""
        if self.lo == self.hi or (sent < MIN_ACTIVE and late < BAD_LATE):   # écran calme : rien à conclure (mais un téléphone qui bloque tout compte)
            return None
        if now - self.changed_at < SETTLE:      # on vient de changer : le retard accumulé avant le changement se résorbe, on ne juge pas tout de suite
            return None
        bad = late > BAD_LATE or (transit is not None and transit > BAD_TRANSIT)
        good = late < GOOD_LATE and (transit is None or transit < GOOD_TRANSIT)
        self.bad = self.bad + (2 if late > 0.6 else 1) if bad else 0   # le téléphone est bloqué presque tout le temps : inutile d'attendre deux secondes
        self.good = self.good + 1 if good else 0
        if self.bad >= DOWN_AFTER and self.level < self.hi:
            if now - self.up_at < 30:                      # on vient de remonter et ça ne tient pas : on attendra plus longtemps
                self.up_after = min(self.up_after * 2, UP_MAX)
            self.level += 1
            self.bad = self.good = 0
            self.changed_at = now
            return self.level, "réseau trop lent" if late > BAD_LATE else "délai réseau élevé"
        if self.good >= self.up_after and self.level > self.lo:
            self.level -= 1
            self.bad = self.good = 0
            self.up_at = now
            if now - self.changed_at > 120:
                self.up_after = UP_AFTER
            self.changed_at = now
            return self.level, "réseau rétabli"
        return None
