"""Régulation automatique de la qualité : si le réseau n'arrive pas à suivre, on envoie moins d'images, plus petites ; s'il va mieux, on remonte doucement.

Aucun réglage n'est fait à l'aveugle : on ne regarde qu'une chose, « le téléphone a-t-il du mal à suivre ? » (accusés de réception en retard,
délai réseau élevé). On descend vite (2 s) pour ne jamais laisser le retard s'accumuler, on remonte lentement (8 s) pour ne pas osciller.
Après un accroc isolé (une coupure de quelques secondes en 4G/5G), on revient d'un coup au niveau d'avant ; si ça ne tient pas, on remonte cran par cran.
"""
from collections import namedtuple

Level = namedtuple("Level", "fps width quality rate")   # fps : plafond (None = celui demandé) ; width : part de la largeur ; quality : écart de qualité JPEG ; rate : part du débit vidéo

LEVELS = [
    Level(None, 1.00, 0, 1.00),
    Level(60, 1.00, 0, 0.60),    # niveaux 0 à 2 : la taille de l'image ne change pas (le texte reste net) ; on joue sur la cadence et le débit de la vidéo
    Level(30, 1.00, -10, 0.50),
    Level(24, 0.85, -20, 0.30),
    Level(24, 0.70, -30, 0.20),  # jamais sous 24 images/s : un film saccaderait, et c'est le débit qui soulage le réseau, pas la cadence
]
PROFILES = {"auto": (0, len(LEVELS) - 1), "eco": (2, len(LEVELS) - 1), "max": (0, 0)}   # niveau le plus fin, niveau le plus léger

BAD_LATE, GOOD_LATE = 0.25, 0.05     # part du temps où le téléphone nous fait attendre
BAD_TRANSIT, GOOD_TRANSIT = 150, 80  # ms de délai réseau
DOWN_AFTER, UP_AFTER, UP_MAX = 2, 5, 10   # secondes de mauvais / bon temps avant de changer de niveau
SETTLE = 2.5                         # secondes d'attente après un changement de niveau avant de juger le suivant
INCIDENT = 30                        # secondes sans descente avant qu'une nouvelle soit considérée comme un accroc isolé
OUTAGE_MAX, OUTAGE_REST = 4, 2.5     # une coupure franche ne dit rien du débit : on ne juge pas pendant (4 s au plus), ni juste après
MIN_ACTIVE = 5                       # images envoyées dans la seconde pour que la mesure compte (écran calme : on ne conclut rien)


class Regulator:
    def __init__(self, profile: str = "auto"):
        self.profile = profile if profile in PROFILES else "auto"
        self.lo, self.hi = PROFILES[self.profile]
        self.level = self.lo
        self.bad = self.good = 0
        self.up_after, self.changed_at, self.up_at = UP_AFTER, -1e9, -1e9
        self.proven = 0       # bonnes secondes déjà vues : tant que le réseau n'a pas fait ses preuves (ouverture), un silence compte comme de la lenteur
        self.silent = self.choppy = 0
        self.rest_until = -1e9  # secondes de coupure franche à la suite ; fin du répit après une coupure
        self.down_at, self.back = -1e9, None    # dernière descente ; niveau à retrouver d'un coup après un accroc isolé (None : cran par cran)

    def update(self, now: float, late: float, transit: float | None, sent: int, heard: bool | None = True) -> tuple[int, str] | None:
        """Appelée chaque seconde. Renvoie (nouveau niveau, raison) si le niveau change. heard : le téléphone a-t-il répondu ?
        True : régulièrement ; None : oui, mais avec un long silence (début ou fin de coupure… ou réseau très lent) ; False : plus du tout."""
        if not heard and late > BAD_LATE and self.proven >= 3:        # plus aucune réponse : le réseau est coupé, pas lent ; alléger l'image n'y changerait rien
            self.silent += 1
            self.choppy = self.choppy + 1 if heard is None else 0
            if self.silent <= OUTAGE_MAX and self.choppy < 2:   # deux secondes hachées de suite : ce n'est pas une coupure, c'est un réseau lent
                self.rest_until = now + OUTAGE_REST
                return None
        elif heard:
            self.silent = self.choppy = 0
        if now < self.rest_until and self.silent == 0:   # le retard de la coupure se résorbe
            return None
        if self.lo == self.hi or (sent < MIN_ACTIVE and late < BAD_LATE):   # écran calme : rien à conclure (mais un téléphone qui bloque tout compte)
            return None
        if now - self.changed_at < SETTLE:      # on vient de changer : le retard accumulé avant le changement se résorbe, on ne juge pas tout de suite
            return None
        bad = late > BAD_LATE or (transit is not None and transit > BAD_TRANSIT)
        good = late < GOOD_LATE and (transit is None or transit < GOOD_TRANSIT)
        self.bad = self.bad + (2 if late > 0.6 else 1) if bad else 0   # le téléphone est bloqué presque tout le temps : inutile d'attendre deux secondes
        self.good = self.good + 1 if good else 0
        self.proven += good
        if self.bad >= DOWN_AFTER and self.level < self.hi:
            if now - self.up_at < 30:                      # on vient de remonter et ça ne tient pas : on attendra plus longtemps
                self.up_after, self.back = min(self.up_after * 2, UP_MAX), None
            elif now - self.down_at > INCIDENT:
                self.back = self.level
            self.down_at = now
            self.level += 1
            self.bad = self.good = 0
            self.changed_at = now
            return self.level, "réseau trop lent" if late > BAD_LATE else "délai réseau élevé"
        if self.good >= self.up_after and self.level > self.lo:
            self.level, self.back = self.level - 1 if self.back is None else min(self.back, self.level - 1), None
            self.bad = self.good = 0
            if now - self.down_at > self.up_after + SETTLE + 1:   # les remontées tiennent : la suivante attendra moins
                self.up_after = max(UP_AFTER, self.up_after // 2)
            self.up_at = now
            if now - self.changed_at > 120:
                self.up_after = UP_AFTER
            self.changed_at = now
            return self.level, "réseau rétabli"
        return None
