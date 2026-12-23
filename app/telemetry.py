"""Mesures d'un flux : temps de chaque image (PC puis téléphone), cadence, débit, retard, bilan de session.

Le PC note, pour chaque image envoyée : fin de capture, fin d'encodage, envoi (horloge du PC, en millisecondes).
Le téléphone renvoie, par lots d'une seconde : réception, fin de décodage, affichage (horloge du téléphone) pour les images
qu'il a réellement affichées. Un petit échange de ping/pong donne l'écart entre les deux horloges.
Tout le calcul se fait ici, côté PC : le téléphone n'a presque rien à calculer.
"""
import statistics
import time
from collections import deque

KEEP = 900          # images gardées en attente de la réponse du téléphone (≈ 10 s à 90 images/s)
FREEZE = 200        # ms sans nouvelle image, alors que ça bouge : le téléphone voit l'image figée
WINDOW = 2.0        # secondes glissantes utilisées pour les chiffres affichés


def now_ms() -> float:
    return time.perf_counter() * 1000


def median(values) -> float | None:
    values = list(values)
    return round(statistics.median(values), 1) if values else None


def percentile(values, p: float) -> float | None:
    values = sorted(values)
    if not values:
        return None
    return round(values[min(len(values) - 1, int(p / 100 * len(values)))], 1)


class Clock:
    """Écart entre l'horloge du téléphone et celle du PC (PC - téléphone), pris sur l'échange le plus rapide."""

    def __init__(self):
        self.offset: float | None = None
        self.rtt: float | None = None

    def update(self, offset: float, rtt: float) -> None:
        if rtt >= 0 and (self.rtt is None or rtt <= self.rtt * 1.5):   # on ne se laisse pas tromper par un échange lent
            self.offset, self.rtt = float(offset), float(rtt)


class Telemetry:
    def __init__(self, target_fps: int = 60):
        self.target_fps = target_fps
        self.clock = Clock()
        self.sent: dict[int, tuple[float, float, float, int]] = {}   # n -> (capture, encodage, envoi, octets)
        self.order: deque[int] = deque()
        self.window: deque[tuple[float, dict]] = deque()             # (instant d'arrivée, mesures d'une image affichée)
        self.sends: deque[tuple[float, int]] = deque()               # (instant, octets) des images envoyées
        self.t0 = time.perf_counter()
        self.n_sent = self.n_shown = 0
        self.totals: list[float] = []       # latence capture -> affichage, toutes images confondues
        self.fps_seconds: list[int] = []    # images affichées chaque seconde
        self._sec, self._sec_count = int(self.t0), 0
        self.worst = 0.0
        self.events: list[str] = []         # bascules d'encodeur ou de capture
        self.prev: tuple[float, float, float] | None = None    # (capture, réception, affichage) de l'image affichée juste avant, pour repérer les à-coups
        self.gaps = {k: [0, 0, 0] for k in ("cap", "rx", "show")}   # par étape : [écarts > 50 ms, écarts > 100 ms, écarts > 250 ms] entre deux images consécutives en plein mouvement
        self.freezes: list[tuple[float, str]] = []   # gels pas encore relevés : (durée en ms, cause)
        self.waited = self.stalled = 0.0    # temps cumulé (ms) où le PC attendait le téléphone, et où il était lui-même bloqué
        self.sums: dict[int, tuple[float, float]] = {}   # n -> ces deux cumuls à l'envoi de l'image
        self.fprev = None                   # (capture, réception, affichage, cumuls) de l'image affichée juste avant
        self.moving = 0                     # images comptées en plein mouvement

    # ---- côté PC ----
    def frame_sent(self, n: int, t_cap: float, t_enc: float, t_send: float, size: int, work: float = 0.0) -> None:
        self.sent[n] = (t_cap, t_enc, t_send, size, work)   # work : durée de l'encodeur seul (ms)
        self.sums[n] = (self.waited, self.stalled)
        self.order.append(n)
        while len(self.order) > KEEP:
            old = self.order.popleft()
            self.sent.pop(old, None), self.sums.pop(old, None)
        self.n_sent += 1
        now = time.perf_counter()
        self.sends.append((now, size))
        while self.sends and now - self.sends[0][0] > WINDOW:
            self.sends.popleft()

    def event(self, text: str) -> None:
        self.events.append(text)

    # ---- côté téléphone : [n, réception, décodé, affiché] sur l'horloge du téléphone ----
    def frames_shown(self, rows) -> None:
        now, off = time.perf_counter(), self.clock.offset
        for row in rows:
            try:
                n, rx, dec, show = int(row[0]), float(row[1]), float(row[2]), float(row[3])
            except (TypeError, ValueError, IndexError):
                continue
            sent = self.sent.pop(n, None)
            if sent is None or not (rx <= dec + 1 and dec <= show + 1):
                continue
            t_cap, t_enc, t_send, _, work = sent
            self._freeze(t_cap, rx, show, self.sums.pop(n, (0.0, 0.0)), len(row) > 4 and row[4])
            m = {"enc": t_enc - t_cap, "work": min(work, t_enc - t_cap), "dec": dec - rx, "show": show - dec}
            if off is not None:
                m["transit"] = rx + off - t_send
                m["total"] = show + off - t_cap
                if 0 <= m["total"] < 10_000:
                    self.totals.append(m["total"])
                    self.worst = max(self.worst, m["total"])
                else:
                    m.pop("transit"), m.pop("total")
            self.n_shown += 1
            cur = (t_cap, rx + off if off is not None else None, show + off if off is not None else None)
            if self.prev is not None and cur[0] > self.prev[0]:
                steps = ("cap", cur[0] - self.prev[0]), *(((k, c - p) for k, c, p in (("rx", cur[1], self.prev[1]), ("show", cur[2], self.prev[2])) if c is not None and p is not None))
                if steps[0][1] < 300:   # on ne compte que pendant un mouvement continu : un écran qui ne bouge pas n'est pas une saccade
                    self.moving += 1
                    for k, g in steps:
                        for i, lim in enumerate((50, 100, 250)):
                            self.gaps[k][i] += g > lim
            self.prev = cur
            self.window.append((now, m))
            sec = int(now)
            if sec != self._sec:
                self.fps_seconds.append(self._sec_count)
                self._sec, self._sec_count = sec, 0
            self._sec_count += 1
        while self.window and now - self.window[0][0] > WINDOW:
            self.window.popleft()

    def _freeze(self, cap: float, rx: float, show: float, sums: tuple[float, float], fresh) -> None:
        """L'image est-elle restée figée avant celle-ci, et à cause de quoi ? fresh : l'écran du téléphone était éteint ou Hover caché, on ne compte pas."""
        prev, self.fprev = self.fprev, (cap, rx, show, sums)
        if prev is None or fresh or show - prev[2] < FREEZE or cap <= prev[0]:   # même instant de capture : c'est la version nette de l'image déjà affichée
            return
        gap, g_cap, g_rx = show - prev[2], cap - prev[0], rx - prev[1]
        if g_cap >= 0.6 * gap:                      # aucune image capturée pendant ce temps : attente du réseau, PC bloqué, ou simplement rien n'a bougé
            wait, stall = sums[0] - prev[3][0], sums[1] - prev[3][1]
            if max(wait, stall) < 0.5 * g_cap:
                return
            cause = "réseau" if wait >= stall else "pc"
        else:
            cause = "réseau" if g_rx >= 0.6 * gap else "téléphone"
        self.freezes.append((gap, cause))

    def take_freezes(self) -> list[tuple[float, str]]:
        out, self.freezes = self.freezes, []
        return out

    # ---- ce qu'on affiche ----
    def snapshot(self) -> dict:
        ms = [m for _, m in self.window]
        shown = len(ms) / WINDOW
        sent = len(self.sends) / WINDOW
        transit = [m["transit"] for m in ms if "transit" in m]
        jitter = round(statistics.pstdev(transit), 1) if len(transit) > 2 else None
        return {
            "fps": round(shown), "target": self.target_fps, "skipped": max(0, round(sent - shown)),
            "kbps": round(sum(s for _, s in self.sends) * 8 / 1000 / WINDOW),
            "enc": median(m["enc"] for m in ms), "transit": median(transit), "dec": median(m["dec"] + m["show"] for m in ms),
            "encode": median(m["work"] for m in ms), "grab": median(m["enc"] - m["work"] for m in ms),
            "decode": median(m["dec"] for m in ms), "show": median(m["show"] for m in ms),
            "total": median(m["total"] for m in ms if "total" in m), "jitter": jitter,
            "rtt": round(self.clock.rtt) if self.clock.rtt is not None else None,
            "mouvement": self.moving, "ecarts": {k: list(v) for k, v in self.gaps.items()},
        }

    def summary(self) -> dict:
        """Bilan de fin de session."""
        seconds = self.fps_seconds[1:] or self.fps_seconds   # la première seconde est partielle
        return {
            "duree": round(time.perf_counter() - self.t0), "images": self.n_sent, "affichees": self.n_shown,
            "ignorees": round(100 * (1 - self.n_shown / self.n_sent)) if self.n_sent and self.n_shown else None,
            "cadence": median(seconds), "latence_med": median(self.totals), "latence_p95": percentile(self.totals, 95),
            "pire": round(self.worst, 1) if self.totals else None, "bascules": list(self.events),
            "mouvement": self.moving, "ecarts": {k: list(v) for k, v in self.gaps.items()},   # [>50 ms, >100 ms, >250 ms] à la capture, à la réception, à l'affichage
        }
