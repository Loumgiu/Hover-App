"""Flux d'une fenêtre vers le téléphone : capture par la carte graphique, vidéo H.264 quand ça bouge, image nette à l'arrêt.

Un fil d'exécution par téléphone connecté fait tout (capture, encodage) et dépose les messages à envoyer.
- Sans mouvement soutenu (frappe, clic, page fixe) : des JPEG nets, comme avant.
- Mouvement soutenu (vidéo, défilement) : H.264 si le téléphone sait le lire, sinon des JPEG plus légers.
- 0,2 s après la fin du mouvement : un dernier JPEG net remplace l'image vidéo.
Le téléphone accuse réception de chaque image : s'il est en retard, on saute des images au lieu d'accumuler du délai.
"""
import fractions
import logging
import struct
import threading
import time
from collections import deque

import numpy as np
import win32api
import win32con

from . import capture, inputs, winapi
from .regulation import LEVELS, Regulator
from .telemetry import Telemetry, now_ms
from .winapi import Rect

log = logging.getLogger("uvicorn.error")

JPEG, DELTA, KEY = 0, 1, 2          # premier octet de chaque image (protocole v=2), suivi du numéro d'image sur 4 octets
MAX_PENDING = 5                     # images envoyées et pas encore affichées par le téléphone
BLACK_AFTER = 2.0                   # secondes d'image toute noire avant d'en avertir le téléphone
PENDING_TIMEOUT = 0.7               # accusé de réception perdu : on repart quand même
MOTION_COUNT, MOTION_SPAN = 5, 0.30  # 5 changements en 0,3 s = mouvement soutenu
FILM_SETTLE = 0.70                  # la même chose dans un film regardé sans toucher à l'écran : une grosse image à chaque micro-pause retarderait la reprise
SETTLE = 0.20                       # calme nécessaire avant l'image nette
MOTION_AREA = 0.03                  # part de l'image qui doit changer pour compter comme mouvement (en dessous : curseur clignotant, petit indicateur…)
HOLD = 0.5                          # une fois en mode vidéo, on y reste ce temps après le dernier mouvement : pas d'aller-retour vidéo/net sur une pause brève
SMALL_EVERY = 0.25                  # petits changements isolés : une image nette au plus toutes les 0,25 s
SOFT_AREA = 0.01                    # petits changements continus sur au moins 1 % de l'image : une vidéo calme (personnage qui parle), pas un indicateur
FILM_MEMORY = 30.0                  # secondes : après un vrai mouvement, une scène calme reste une vidéo, même si presque rien ne bouge
HEAVY = 48_000                      # octets : au-delà, l'image part par une voie fiable, où elle fait la queue
BLIND, BLIND_MAX = 0.5, 2.0         # réponses en retard : part du débit récent envoyée sans les attendre, et pendant combien de secondes
MAX_HEAVY = 200_000                 # octets de grosses images en route : au-delà (et dès 2 images), on attend. Dix images de 150 Ko en file, c'est 4 s de blocage à 3 Mbit/s
LIGHT, LIGHT_QUALITY = 0.6, 50      # image légère : part de la largeur et qualité ; 3 à 5 fois moins d'octets, la nette suit dès que ça se calme
LIGHT_OVER = 0.12                   # secondes : si l'image nette met plus que ça à passer (ou si on ne sait pas encore), une légère part d'abord
CHECK_EVERY = 0.5                   # écran calme : contrôle par l'ancienne capture, au cas où la carte graphique ne signale rien


def _pixels(img: np.ndarray, step: int) -> np.ndarray:
    """Un point sur `step`, chaque pixel BGRA lu comme un seul entier : comparer deux images coûte 4 fois moins cher."""
    if img.strides[2] != 1:
        img = np.ascontiguousarray(img)
    return img.view(np.uint32)[::step, ::step, 0]


def real_change(a: np.ndarray | None, b: np.ndarray, area: float = 0.0004) -> bool:
    """Vrai changement d'image ? Une lecture vidéo dans un navigateur redonne souvent l'image presque identique (bruit de ±1 sur quelques pixels) :
    l'envoyer double le débit et rend la cadence irrégulière. Seuls comptent les pixels qui changent d'au moins 7 niveaux."""
    if a is None or a.shape != b.shape:
        return True
    x, y = _pixels(a, 2), _pixels(b, 2)
    diff = ((x ^ y) & 0x00FFFFFF) != 0                    # d'abord les pixels différents (très rapide), puis l'ampleur seulement sur un échantillon d'entre eux
    count, need = int(np.count_nonzero(diff)), area * diff.size
    if count < need:
        return False
    step = max(1, count // 8000)
    rows, cols = np.divmod(np.flatnonzero(diff)[::step], diff.shape[1])
    d = a[rows * 2, cols * 2, :3].astype(np.int16) - b[rows * 2, cols * 2, :3]
    return int((np.abs(d) > 6).any(axis=1).sum()) * step >= need


def changed_fraction(a: np.ndarray | None, b: np.ndarray) -> float:
    """Part de l'image qui a changé entre deux captures (comparaison sur un point sur quatre : assez fin pour mesurer une surface)."""
    if a is None or a.shape != b.shape:
        return 1.0
    diff = ((_pixels(a, 4) ^ _pixels(b, 4)) & 0x00FFFFFF) != 0
    return np.count_nonzero(diff) / max(1, diff.size)


# ---- Capture ----
_gpu_owner = threading.Lock()       # Windows n'accepte qu'une capture par écran : le premier flux la prend, un éventuel second utilise mss


def same_picture(a: np.ndarray | None, b: np.ndarray | None) -> bool:
    """Mêmes couleurs ? (le 4e octet est ignoré : les deux méthodes de capture ne le remplissent pas pareil)"""
    if a is None or b is None or a.shape != b.shape:
        return False
    x, y = (np.ascontiguousarray(v).view(np.uint32) for v in (a, b))
    return not np.any((x ^ y) & 0x00FFFFFF)


class Source:
    """Donne les nouvelles images d'un rectangle d'écran. À n'utiliser que depuis un seul fil."""

    def __init__(self, gpu: bool = True):
        self.gpu, self.cam, self.device, self.origin, self.size = gpu, None, None, (0, 0), (0, 0)
        self.rect, self.last, self.gen, self.retry_at, self.check_at, self.missed, self.owner = None, None, None, 0.0, 0.0, 0, False

    def _open(self, device: str) -> None:
        self._close()
        if not self.gpu or time.perf_counter() < self.retry_at or not _gpu_owner.acquire(blocking=False):
            return
        self.owner = True
        try:
            import dxcam
            factory = dxcam.DXFactory()   # instance unique
            for d, outs in enumerate(factory.outputs):
                for o, out in enumerate(outs):
                    out.update_desc()
                    if out.devicename == device:
                        self.cam = dxcam.create(device_idx=d, output_idx=o, output_color="BGRA", processor_backend="numpy")
                        c = out.desc.DesktopCoordinates
                        self.device, self.origin, self.size = device, (c.left, c.top), (c.right - c.left, c.bottom - c.top)
                        return
            raise RuntimeError(f"écran {device} introuvable")
        except Exception as e:
            log.info("[flux] capture par la carte graphique indisponible (%s)", e)
            self._close()
            self.retry_at = time.perf_counter() + 2

    def _close(self) -> None:
        cam, self.cam, self.device = self.cam, None, None
        if cam is not None:
            try:
                cam.release()
            except Exception:
                pass
        if self.owner:
            self.owner = False
            _gpu_owner.release()

    close = _close

    @staticmethod
    def _slow(rect: Rect) -> np.ndarray | None:
        f = capture.grab_raw(rect)
        return None if f is None else np.frombuffer(f.bgra, np.uint8).reshape(f.height, f.width, 4)

    def refresh(self) -> None:
        """La prochaine capture renverra l'image entière même si rien n'a bougé (changement de taille d'affichage)."""
        self.rect = None

    def grab(self, rect: Rect) -> np.ndarray | None:
        """Nouvelle image BGRA, ou None si rien n'a changé (ou fenêtre hors de l'écran)."""
        now = time.perf_counter()
        rect = capture.clamp_to_screen(rect)
        if rect is None:
            return None
        if self.gen != capture.generation():            # écran pivoté : tout est à rouvrir
            self.gen, self.rect = capture.generation(), None
            self._close()
        if rect != self.rect:
            self.rect, self.last, self.missed = rect, None, 0
            device = win32api.GetMonitorInfo(win32api.MonitorFromRect(
                (rect.left, rect.top, rect.left + rect.width, rect.top + rect.height), win32con.MONITOR_DEFAULTTONEAREST))["Device"]
            if device != self.device:
                self._open(device)
        elif self.cam is None and self.gpu and now >= self.retry_at:
            self.retry_at = now + 0.5
            self.rect = None                             # la capture rapide s'est peut-être libérée
        x, y = rect.left - self.origin[0], rect.top - self.origin[1]
        inside = self.cam is not None and x >= 0 and y >= 0 and x + rect.width <= self.size[0] and y + rect.height <= self.size[1]
        if inside and self.last is not None and self.missed < 3:
            try:
                img = self.cam.grab(region=(x, y, x + rect.width, y + rect.height))
            except Exception as e:
                log.info("[flux] capture par la carte graphique interrompue (%s)", e)
                self._close()
                self.rect, self.retry_at = None, now + 1
                return None
            if img is None:
                if now < self.check_at:
                    return None
                self.check_at = now + CHECK_EVERY
                img = self._slow(rect)
                if img is None or same_picture(img, self.last):
                    return None
                self.missed += 1                         # un changement que la carte graphique n'a pas signalé
            else:
                self.missed, self.check_at = 0, now + CHECK_EVERY
                if np.array_equal(img, self.last):       # autre chose a bougé à l'écran, pas cette fenêtre
                    return None
        else:
            img = self._slow(rect)
            if img is None or (self.last is not None and np.array_equal(img, self.last)):
                return None
            self.check_at = now + CHECK_EVERY
        self.last = img
        return img


def fine_timer() -> None:
    """Windows réveille par défaut les attentes (Event.wait, verrous) tous les 15,6 ms : 64 images/s au mieux. On demande 1 ms."""
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass


fine_timer()


class Prefetch:
    """Capture en avance : un fil prend les images pendant que le fil du flux encode la précédente.
    À 120 images/s chaque étape (capture ≈ 2,5 ms, encodage ≈ 3 ms) tient dans les 8 ms disponibles, mais pas leur somme ajoutée au reste."""

    def __init__(self, source, fps_of):
        self.source, self.fps_of = source, fps_of
        self.slow_ms = 0.0
        self.rect, self.slot, self.lock, self.stop = None, None, threading.Lock(), threading.Event()
        self.thread = threading.Thread(target=self._run, name="capture-avance", daemon=True)
        self.thread.start()

    def take(self, rect):
        """La plus récente image pas encore prise pour ce rectangle (None s'il n'y en a pas de nouvelle)."""
        self.rect = rect
        with self.lock:
            slot, self.slot = self.slot, None
        return slot[1] if slot is not None and slot[0] == rect else None

    def _run(self):
        last = 0.0
        while not self.stop.is_set():
            rect = self.rect
            if rect is None:
                time.sleep(0.002)
                continue
            gap = 1 / (self.fps_of() * 1.3) - (time.perf_counter() - last)   # un peu plus vite que l'encodage, pas plus : inutile de saturer la carte graphique
            if gap > 0.0008:
                time.sleep(gap - 0.0005)
                continue
            begun = time.perf_counter()
            try:
                img = self.source.grab(rect)
                self.slow_ms += max(0.0, (time.perf_counter() - begun) * 1000 - 100)   # capture anormalement longue
            except Exception:
                log.exception("[flux] capture interrompue")
                img = None
                self.stop.wait(0.05)
            if img is None:
                time.sleep(0.0005)
                continue
            last = begun          # compté depuis le début de la capture : sa durée ne s'ajoute pas à l'attente
            with self.lock:
                self.slot = (rect, img)

    def close(self):
        self.stop.set()
        self.thread.join(1.5)


# ---- Encodage vidéo ----
def codec_string(data: bytes) -> str | None:
    """Nom du codec pour le navigateur (« avc1.42002a »), lu dans l'en-tête SPS de la première image."""
    i = data.find(b"\x00\x00\x01")
    while i >= 0 and i + 6 < len(data):
        if data[i + 3] & 0x1F == 7:
            return "avc1." + data[i + 4:i + 7].hex()
        i = data.find(b"\x00\x00\x01", i + 3)
    return None


# Réglages « sans file d'attente » des autres marques (AMD, Intel). Non essayés sur ces cartes : s'ils échouent à l'ouverture, on passe au suivant, puis au processeur.
LOW_LATENCY = {
    "h264_amf": {"usage": "ultralowlatency", "quality": "speed", "rc": "vbr_latency"},
    "h264_qsv": {"preset": "veryfast", "look_ahead": "0", "async_depth": "1"},
    "hevc_amf": {"usage": "ultralowlatency", "quality": "speed", "rc": "vbr_latency"},
    "hevc_qsv": {"preset": "veryfast", "look_ahead": "0", "async_depth": "1"},
    "av1_amf": {"usage": "ultralowlatency", "quality": "speed", "rc": "vbr_latency"},
    "av1_qsv": {"preset": "veryfast", "look_ahead": "0", "async_depth": "1"},
}
HEVC_CODEC = "hev1.1.6.L153.B0"   # H.265 profil Main, niveau 5.1
AV1_CODEC = "av01.0.13M.08"   # niveau 5.1, 8 bits : accepte toutes nos tailles d'image


class H264:
    """Encodeur sans délai : une image entre, une image sort. Carte graphique d'abord, processeur à défaut."""

    def __init__(self, width: int, height: int, sharp: bool, fps: int, names=None, rate_scale: float = 1.0, codec: str = "h264", max_rate: float | None = None, burst: int | None = None):
        import av
        names = names or {"av1": ("av1_nvenc", "av1_amf", "av1_qsv"), "hevc": ("hevc_nvenc", "hevc_amf", "hevc_qsv")}.get(codec, ("h264_nvenc", "h264_amf", "h264_qsv", "libx264"))
        self.av, self.width, self.height, self.ctx, self.codec = av, width, height, None, codec
        rate = int((30_000_000 if sharp else 12_000_000) * rate_scale)
        if max_rate:
            rate = max(400_000, min(rate, int(max_rate)))   # plafond mesuré sur la liaison : un débit au-dessus de ce que le réseau écoule ne fait que créer du retard
        buf = rate // 8 if burst is None else max(rate // 60, min(rate // 8, burst * 8))   # réserve de l'encodeur (bits) : c'est elle qui limite le poids d'une image complète
        for name in names:
            nv = name.endswith("_nvenc")
            try:
                c = av.CodecContext.create(name, "w")
                c.width, c.height, c.pix_fmt = width, height, "bgr0" if nv else "nv12" if name.endswith("_qsv") else "yuv420p"
                c.time_base, c.framerate, c.gop_size, c.max_b_frames = fractions.Fraction(1, 1_000_000), fps, 100_000, 0
                capped = bool(max_rate) or rate_scale < 1.0   # réseau limité : débit constant strict (la qualité constante ne respecte pas le plafond)
                c.bit_rate = rate if capped else rate // 2
                common = {"maxrate": str(rate), "bufsize": str(buf), **({"profile": "baseline"} if codec == "h264" else {})}   # sans images réordonnées : le téléphone affiche chaque image dès son arrivée
                if nv:
                    extra = {"preset": "p3", "tune": "ull", **({"rc": "cbr"} if capped else {"rc": "vbr", "cq": "24" if sharp else "29"}), "zerolatency": "1", "delay": "0", **({"multipass": "qres"} if buf < rate // 8 else {})}   # les images fixes restent nettes (JPEG) : en mouvement, un peu moins de débit ne se voit pas
                elif name == "libx264":
                    extra = {"preset": "ultrafast", "tune": "zerolatency", "crf": "20" if sharp else "26"}
                else:
                    extra = LOW_LATENCY.get(name, {})
                if nv or name == "libx264":
                    extra["forced-idr"] = "1"   # image complète à la demande, sans refaire l'encodeur
                c.options = {**common, **extra}
                if not nv:
                    c.colorspace, c.color_range = 6, 1   # BT.601, comme les JPEG
                c.open()
                self.ctx, self.name = c, name
                return
            except Exception as e:
                log.info("[flux] encodeur %s indisponible (%s)", name, e)
        raise RuntimeError(f"aucun encodeur {codec}")

    @property
    def can_force(self) -> bool:
        """Sait produire une image complète sans être refait (≈ 5 ms au lieu de ≈ 100)."""
        return self.name.endswith("_nvenc") or self.name == "libx264"

    def _frame(self, img: np.ndarray, fmt: str):
        """L'image copiée telle quelle quand c'est possible (≈ 0,2 ms au lieu de 2 à 3)."""
        h, w = img.shape[:2]
        try:
            f = self.av.VideoFrame(w, h, fmt)
            f.planes[0].update(np.ascontiguousarray(img).reshape(-1))
            return f
        except Exception:      # largeur que la bibliothèque aligne autrement
            return self.av.VideoFrame.from_ndarray(img, format="bgra")

    def encode(self, img: np.ndarray, force: bool = False) -> tuple[bytes, bool]:
        same = img.shape == (self.height, self.width, 4)
        f = self._frame(img, "bgr0" if same and self.ctx.pix_fmt == "bgr0" else "bgra")
        if f.format.name != self.ctx.pix_fmt or not same:
            f = f.reformat(self.width, self.height, self.ctx.pix_fmt, **({} if self.ctx.pix_fmt == "bgr0" else {"dst_colorspace": "ITU601"}))
        if force:
            f.pict_type = self.av.video.frame.PictureType.I
        f.pts, f.time_base = int(time.perf_counter() * 1e6), self.ctx.time_base
        out = self.ctx.encode(f)
        return b"".join(bytes(p) for p in out), any(p.is_keyframe for p in out)


# ---- Flux ----
class Stream:
    def __init__(self, hwnd: int, emit, max_width: int, quality: int, fps: int = 120, v2: bool = False, video: bool = False, source: Source | None = None, profile: str = "auto", av1: bool = False, ts: bool = False, hevc: bool = False):
        self.hevc = hevc and video and v2   # H.265 demandé (le téléphone sait le lire) ; retombe sur H.264 si la carte ne sait pas l'encoder
        self.av1 = av1 and video and v2   # AV1 demandé (le téléphone sait le lire) ; retombe sur H.264 si la carte ne sait pas l'encoder
        self.base = (max_width, quality, fps)   # ce que le téléphone demande ; la régulation en déduit ce qui est réellement envoyé
        self.width_scale, self.view_w, self.still_quality = 1.0, None, quality
        self.regulator, self.rate_scale, self.late_acc, self.late_since, self.reg_at, self.reg_sent, self.reg_prev = Regulator(profile), 1.0, 0.0, None, 0.0, 0, None
        self.hwnd, self.emit, self.max_width, self.quality, self.fps, self.v2, self.video = hwnd, emit, max_width, quality, fps, v2, video and v2
        self.calm = self.reg_acked = 0
        self.work_ms = 0.0   # durée de la dernière passe dans l'encodeur (ms)
        self.rate_cap: float | None = None   # débit maximal (bit/s) déduit de ce que le réseau a réellement écoulé quand il a pris du retard
        self.ts = ts and v2   # l'en-tête de chaque image porte aussi l'instant de capture : le téléphone s'en sert pour lisser la lecture
        self.source, self.enc, self.seq, self.acked, self.sent_at = source or Source(), None, 0, 0, 0.0
        self.stop, self.wake, self.need_key = threading.Event(), threading.Event(), False
        self.acked_at, self.mute = time.perf_counter(), 0.0
        self.last_size = 0
        self.flow = 0.0                                  # octets/s que le réseau a écoulés récemment
        self.heavy: deque[tuple[int, int]] = deque()     # (numéro, octets) des grosses images pas encore accusées
        self.speed: float | None = None                  # octets/s mesurés sur les grosses images ; None : on ne sait pas encore (ouverture)
        self.still_bytes = 120_000                       # poids de la dernière image nette
        self.flights: dict[int, tuple] = {}              # grosses images en route : numéro → (départ, octets, sorte, seule en route)
        self.trips: list[tuple] = []                     # leurs trajets, pour le suivi : (heure, sorte, Ko, ms)
        self.health, self.blocked = (lambda: ""), False    # état de la liaison (posé par le serveur) ; blocage en cours, déjà noté dans le journal
        self.lossy = lambda: False   # vrai quand les images partent par UDP (pertes possibles)
        self.renew = False   # réglages changés (débit, cadence) : l'encodeur est à refaire à la prochaine image
        self.size, self.cursor, self.win, self.stats = None, "?", None, {JPEG: 0, DELTA: 0, KEY: 0}
        self.recent, self.best = deque(), 0   # meilleure cadence atteinte sur une seconde
        self.state, self.state_at, self.dark_since = None, 0.0, None   # situation particulière annoncée au téléphone (PC verrouillé, programme en administrateur)
        self.telemetry, self.t_cap, self.last_encoder = Telemetry(min(165, fps)), 0.0, None   # mesures ; instant (ms) où l'image en cours a été capturée
        self.thread = threading.Thread(target=self._run, name=f"flux-{hwnd}", daemon=True)

    # appelés depuis le serveur
    def start(self): self.thread.start()

    def close(self):
        self.stop.set(); self.wake.set()

    def ack(self, n: int):
        n = min(int(n), self.seq)
        if n > self.acked:
            t = time.perf_counter()
            self.mute = max(self.mute, t - max(self.acked_at, self.sent_at if self.seq == self.acked + 1 else 0.0))   # plus long silence du téléphone alors qu'une image était en route
            self.acked, self.acked_at = n, t
            self._landed(n, t)
        self.wake.set()

    def _landed(self, n: int, t: float) -> None:
        """Grosses images arrivées : leur durée de trajet donne la vitesse du réseau."""
        for k in [k for k in list(self.flights) if k <= n]:
            begun, size, sort, alone = self.flights.pop(k)
            took = t - begun
            if len(self.trips) < 200 and (size > HEAVY or took > 0.2):
                self.trips.append((round(time.time(), 1), sort, size // 1024, round(took * 1000)))
            speed = size / max(took - (self.telemetry.clock.rtt or 30) / 1000, 0.01)
            if size > HEAVY and (alone or (self.speed is not None and speed < self.speed)):   # derrière une autre, elle a surtout attendu : ne compte que si c'est plus lent
                self.speed = speed if self.speed is None else 2 / (1 / self.speed + 1 / speed)   # moyenne des durées, pas des vitesses : un ralentissement se voit tout de suite

    def take_trips(self) -> list[tuple]:
        out, self.trips = self.trips, []
        return out

    def _busy(self) -> bool:
        """Une image fixe ou une grosse image est encore en route."""
        self._jammed()
        return self.v2 and bool(self.heavy)

    def _cost(self) -> float | None:
        """Secondes que prendrait une image nette sur ce réseau (None : pas encore mesuré)."""
        return None if self.speed is None else self.still_bytes / self.speed

    def _light_first(self) -> bool:
        """L'image nette bloquerait-elle la suite ? Alors une légère part d'abord."""
        cost = self._cost()
        return self.v2 and (cost is None or cost > LIGHT_OVER or self._busy())

    def stuck(self, limit: float = 1.0) -> bool:
        """Plus aucun accusé depuis plus d'une seconde alors que des images sont parties : la liaison UDP est peut-être morte."""
        return self.seq - self.acked > 1 and time.perf_counter() - self.acked_at > limit

    def key(self): self.need_key = True

    def set_view(self, w: int) -> None:
        """Largeur d'affichage voulue par le téléphone, en pixels de son écran (zoom compris)."""
        w = max(240, min(int(w), 4000))
        if w != self.view_w:
            self.view_w, self.renew, self.need_key = w, True, True   # nouvelle taille : encodeur refait, et image complète renvoyée tout de suite
            if hasattr(self.source, "refresh"):
                self.source.refresh()

    def info(self) -> dict:
        """Ce qui est utilisé en ce moment (pour le HUD et le diagnostic)."""
        return {"capture": "carte graphique" if getattr(self.source, "cam", None) is not None else "écran (méthode lente)",
                "encoder": getattr(self.enc, "name", None) or ("images nettes" if not self.video else "en attente"),
                "regul": {"profile": self.regulator.profile, "level": self.regulator.level, "levels": len(LEVELS)}}

    # fil du flux
    def max_pending(self) -> int:
        """Images en vol permises : toujours ~80 ms de vidéo (5 images à 60/s, 10 à 120/s), sinon l'aller-retour réseau plafonnerait la cadence."""
        rtt = self.telemetry.clock.rtt
        return min(48, max(MAX_PENDING, round(self.fps * (0.07 + (rtt if rtt is not None else 30) / 1000))))

    def _jammed(self) -> bool:
        """Trop de grosses images en route : en ajouter ne ferait que retarder tout ce qui suit."""
        while self.heavy and self.heavy[0][0] <= self.acked:
            self.heavy.popleft()
        limit = 100_000 if self.speed is None else min(MAX_HEAVY, max(60_000, self.speed * 0.25))   # un quart de seconde de file au plus
        return len(self.heavy) > 1 and sum(n for _, n in self.heavy) >= limit

    def _blind(self, wait: float) -> float:
        """Les réponses tardent : secondes à attendre avant l'image suivante. On continue à la moitié du débit que le réseau écoulait juste avant :
        si seules les réponses sont bloquées, l'image reste en mouvement ; si le réseau est lent, sa file se vide quand même."""
        if self.heavy or self.flow <= 0 or time.perf_counter() - self.acked_at > BLIND_MAX:
            return wait
        return min(wait, max(1 / self.fps, self.last_size / (self.flow * BLIND)))

    def _late(self) -> bool:
        wait = PENDING_TIMEOUT
        if self._jammed():     # voie fiable : rien n'est perdu, l'accusé va venir
            return time.perf_counter() - self.sent_at < wait
        if self.lossy():       # UDP : si les dernières images se sont toutes perdues, le téléphone n'en sait rien ; une nouvelle image lui montre le trou
            wait = self._blind(min(wait, max(0.15, 0.08 + 3 * (self.telemetry.clock.rtt or 100) / 1000)))
        return self.seq - self.acked >= self.max_pending() and time.perf_counter() - self.sent_at < wait

    def _send(self, kind: int, data: bytes, sort: str = ""):
        self.seq += 1
        self.sent_at = time.perf_counter()
        t_enc = now_ms()
        self.telemetry.frame_sent(self.seq, self.t_cap or t_enc, t_enc, t_enc, len(data), self.work_ms if kind != JPEG else 0.0)
        self.stats[kind] += 1
        self.last_size = len(data)
        if len(data) > HEAVY or kind == JPEG:
            self.flights[self.seq] = (self.sent_at, len(data), sort or ("nette" if kind == JPEG else "vidéo"), not self.flights)
            self.heavy.append((self.seq, len(data)))
        self.recent.append(self.sent_at)
        while self.sent_at - self.recent[0] > 1:
            self.recent.popleft()
        self.best = max(self.best, len(self.recent))
        if self.v2:
            head = struct.pack(">BII", kind, self.seq, int(self.t_cap or t_enc) & 0xFFFFFFFF) if self.ts else struct.pack(">BI", kind, self.seq)
            self.emit(head + data)
        else:
            self.emit(data)

    def _mark_late(self, now: float, late: bool) -> None:
        """Compte le temps passé à attendre le téléphone (accusés de réception en retard) : c'est le signe que le réseau ne suit pas."""
        if late and self.late_since is None:
            self.late_since = now
        elif not late and self.late_since is not None:
            self.late_acc, self.late_since = self.late_acc + now - self.late_since, None

    def _watch_block(self) -> None:
        """Note dans le journal les longs silences du téléphone et l'état de la liaison à ce moment : de quoi en trouver la cause après coup."""
        if self.stuck() != self.blocked:
            self.blocked = not self.blocked
            log.info("[blocage] %s, %d s après l'ouverture : image %d envoyée, %d reçue | %s", "le téléphone ne répond plus depuis 1 s" if self.blocked else "le téléphone répond à nouveau",
                     time.perf_counter() - self.telemetry.t0, self.seq, self.acked, self.health())

    def _regulate(self, now: float) -> None:
        """Une fois par seconde : le réseau suit-il ? sinon on allège, s'il va mieux on remonte."""
        if self.reg_prev is None:
            self.reg_prev, self.reg_at = now, now + 1.0
            return
        if now < self.reg_at:
            return
        span, self.reg_prev = max(0.2, now - self.reg_prev), now
        late = self.late_acc + (now - self.late_since if self.late_since is not None else 0.0)
        self.late_acc, self.reg_at = 0.0, now + 1.0
        if self.late_since is not None:
            self.late_since = now
        sent, self.reg_sent = self.seq - self.reg_sent, self.seq
        waiting = time.perf_counter() - self.acked_at if self.seq > self.acked else 0.0
        heard = self.acked > self.reg_acked and (True if max(self.mute, waiting) < 0.4 else None)
        self.reg_acked, self.mute = self.acked, 0.0   # plus de 0,4 s sans réponse : coupure, pas lenteur
        snap = self.telemetry.snapshot()
        self.flow = max(snap.get("kbps", 0) * 125 if heard else 0.0, self.flow * 0.8)
        before = self.regulator.level
        change = self.regulator.update(now, min(1.0, late / span), snap.get("transit"), sent, heard)
        if change:
            if change[0] > before:      # le réseau n'a pas suivi : le débit qu'il a écoulé pendant ce temps est son plafond (on garde une marge de 30 %)
                cap = 0.7 * snap.get("kbps", 0) * 1000
                if cap > 0:
                    floor = {1: 3_000_000, 2: 1_800_000, 3: 800_000}.get(change[0], 450_000)   # une image simple pèse peu : son débit ne dit pas ce que le réseau sait écouler, un accroc isolé ne doit pas la dégrader
                    self.rate_cap = max(floor, cap if self.rate_cap is None else min(self.rate_cap, cap))
            elif self.rate_cap is not None:      # ça va mieux : on relève le plafond par paliers
                self.rate_cap = None if self.rate_cap > 20_000_000 else self.rate_cap * 1.2
            self.apply_level(*change)
            self.calm = 0
        elif self.rate_cap is not None:       # plafond posé après un ralentissement : il remonte tout seul tant que le réseau suit (une coupure passagère ne doit pas brider la vidéo longtemps)
            self.calm = self.calm + 1 if late / span < 0.05 else 0
            if self.calm >= 5:                # chaque palier coûte une image complète (petit accroc à l'écran) : peu de paliers, et aucun au-dessus du débit que la vidéo utilise vraiment
                self.calm = 0
                self.rate_cap = None if self.rate_cap * 2.5 > (30_000_000 if self.quality >= 80 else 12_000_000) * self.rate_scale else self.rate_cap * 2.5
                self.renew, self.need_key = True, True

    def apply_level(self, level: int, reason: str = "") -> None:
        lv = LEVELS[level]
        width, quality, fps = self.base
        self.width_scale, self.quality = lv.width, max(30, quality + lv.quality)
        self.still_quality = quality if level <= 2 else max(80, self.quality)   # l'image nette au repos garde sa qualité tant que le réseau n'est pas vraiment mauvais
        self.fps, self.rate_scale = (fps if lv.fps is None else min(fps, lv.fps)), lv.rate
        self.renew, self.need_key = True, True            # nouvel encodeur au bon débit, et image complète fraîche
        if hasattr(self.source, "refresh"):
            self.source.refresh()
        self.telemetry.target_fps = min(165, self.fps)
        self.telemetry.event(f"qualité niveau {level} ({reason})")
        snap = self.telemetry.snapshot()
        log.info("[qualité] niveau %d/%d : %s | images/s %s, %s kbit/s, encodage %s ms, trajet %s ms, décodage+affichage %s ms, gigue %s, aller-retour %s, plafond %s", level, len(LEVELS) - 1, reason,
                 snap.get("fps"), snap.get("kbps"), snap.get("enc"), snap.get("transit"), snap.get("dec"), snap.get("jitter"), snap.get("rtt"), None if self.rate_cap is None else round(self.rate_cap / 1e6, 1))
        self.emit({"type": "quality", "level": level, "levels": len(LEVELS), "reason": reason})

    def _check_state(self, now: float) -> None:
        """Une fois par seconde : le PC est-il verrouillé ? le programme refuse-t-il les commandes simulées ? Le téléphone l'affiche."""
        if now < self.state_at:
            return
        self.state_at = now + 1.0
        state = ("locked" if winapi.session_locked() else "admin" if winapi.blocks_input(self.hwnd)
                 else "black" if self.dark_since is not None and now - self.dark_since >= BLACK_AFTER else None)
        if state != self.state:
            self.state = state
            self.emit({"type": "state", "state": state})

    def _geometry(self, size):
        if size != self.size:
            self.size = size
            self.emit({"type": "geometry", "width": size[0], "height": size[1]})

    def out_size(self, img) -> tuple[int, int]:   # dimensions paires : exigées par la vidéo, et identiques pour les deux formats
        cap = min(int(self.max_width * 1.3), self.view_w) if self.view_w else self.max_width   # la taille demandée par l'affichage, dans la limite du réglage Nette/Fluide (+30 % pour le zoom)
        w, h = capture.output_size(capture.Frame(b"", img.shape[1], img.shape[0]), max(240, int(cap * self.width_scale)))
        return max(2, w & ~1), max(2, h & ~1)

    def _jpeg(self, img, quality):
        h, w = max(2, img.shape[0] & ~1), max(2, img.shape[1] & ~1)
        data, _ = capture.encode(capture.Frame(np.ascontiguousarray(img[:h, :w]), w, h), quality=quality, size=self.out_size(img))
        self._geometry(self.out_size(img))
        self.still_bytes = len(data)
        self._send(JPEG, data)

    def _light(self, img):
        """Version réduite et très compressée, que le téléphone agrandit : elle montre tout de suite le changement."""
        h, w = max(2, img.shape[0] & ~1), max(2, img.shape[1] & ~1)
        size = self.out_size(img)
        data, _ = capture.encode(capture.Frame(np.ascontiguousarray(img[:h, :w]), w, h), quality=LIGHT_QUALITY, size=(max(2, round(size[0] * LIGHT)), max(2, round(size[1] * LIGHT))))
        self._geometry(size)
        self._send(JPEG, data, "légère")

    def _burst(self) -> int:
        """Poids permis pour une image vidéo complète : un cinquième de seconde de réseau."""
        return 60_000 if self.speed is None else int(max(24_000, self.speed * 0.2))

    def _video(self, img) -> bool:
        size = self.out_size(img)
        try:
            force, self.need_key = self.need_key, False     # lus avant de construire : une demande arrivée pendant ce temps vaudra pour l'image suivante
            fresh = self.renew or self.enc is None or (self.enc.width, self.enc.height) != size or (force and not self.enc.can_force)
            if fresh:
                self.renew, self.enc = False, None
                if self.hevc:
                    try:
                        self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps, rate_scale=self.rate_scale * 0.7, codec="hevc", max_rate=self.rate_cap, burst=self._burst())   # H.265 : ~30 % de débit en moins
                    except RuntimeError:
                        self.hevc = False
                        self.telemetry.event("H.265 indisponible sur cette carte : retour à H.264")
                if self.enc is None and self.av1:
                    try:
                        self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps, rate_scale=self.rate_scale * 0.7, codec="av1", max_rate=self.rate_cap, burst=self._burst())   # AV1 : ~30 % de débit en moins
                    except RuntimeError:
                        self.av1 = False
                        self.telemetry.event("AV1 indisponible sur cette carte : retour à H.264")
                if self.enc is None:
                    self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps, rate_scale=self.rate_scale, max_rate=self.rate_cap, burst=self._burst())
                if self.enc.name != self.last_encoder:
                    self.telemetry.event(f"encodeur {self.enc.name}")
                    self.last_encoder = self.enc.name
            if size == (img.shape[1] & ~1, img.shape[0] & ~1):
                img = np.ascontiguousarray(img[:size[1], :size[0]])
            t0 = time.perf_counter()
            data, key = self.enc.encode(img, force and not fresh)
            if force and not fresh and not key:             # la carte n'a pas suivi la demande : on refait l'encodeur à la prochaine image
                self.renew = self.need_key = True
            self.work_ms = (time.perf_counter() - t0) * 1000
            self.telemetry.stalled += max(0.0, self.work_ms - 100)
        except Exception as e:
            log.info("[flux] vidéo impossible, retour aux images (%s)", e)
            self.telemetry.event(f"vidéo abandonnée ({self.enc.name if self.enc else 'encodeur indisponible'}) : retour aux images")
            self.video, self.enc = False, None
            return False
        if not data:
            return True
        self._geometry(size)
        if key:
            self.emit({"type": "codec", "codec": AV1_CODEC if self.enc.codec == "av1" else HEVC_CODEC if self.enc.codec == "hevc" else codec_string(data) or "avc1.42002a", "fresh": fresh, "n": self.seq + 1})
        self._send(KEY if key else DELTA, data)
        return True

    def _run(self):
        try:
            self._loop()
        except Exception:
            log.exception("[flux] arrêt inattendu")
        finally:
            if getattr(self, "prefetch", None) is not None:
                self.prefetch.close()
            self.source.close()
            log.info('[flux] fin : %d images nettes ou légères, %d images vidéo (%s), pointe à %d images/s', self.stats[JPEG],
                     self.stats[DELTA] + self.stats[KEY], getattr(self.enc, 'name', 'pas de vidéo'), self.best)
            log.info("[bilan] %s", self.telemetry.summary())
            self.emit(None)

    def _loop(self):
        small_changes = deque(maxlen=MOTION_COUNT)
        changes, due, cursor_at, changed_at, draft, seen, told, draft_t = deque(maxlen=MOTION_COUNT), 0.0, 0.0, time.perf_counter(), None, False, False, 0.0
        black_at, prev, motion_until, small_at, vref, film_until = 0.0, None, 0.0, 0.0, None, 0.0
        jam = False          # des grosses images viennent de bloquer la file
        self.prefetch = Prefetch(self.source, lambda: max(30, self.fps))
        while not self.stop.is_set():
            rect = winapi.get_rect(self.hwnd)
            if rect is None:
                if not winapi.window_exists(self.hwnd):
                    self.emit({"type": "closed"})
                    return
                if seen and not told:   # réduite pendant l'affichage : le téléphone garde la fenêtre et affiche pourquoi l'image ne bouge plus
                    told, self.state = True, "minimized"
                    self.emit({"type": "state", "state": "minimized"})
                self.stop.wait(0.3)
                continue
            if told:                    # la fenêtre est revenue : on le dit tout de suite et on repart d'une image complète
                self.state_at, self.need_key = 0.0, True
            seen, told, now = True, False, time.perf_counter()
            self._check_state(now)
            if (rect.width, rect.height) != self.win:   # taille réelle de la fenêtre : le téléphone s'en sert pour déplacer son pointeur sans attendre
                self.win = (rect.width, rect.height)
                self.emit({"type": "win", "w": rect.width, "h": rect.height})
            if now >= cursor_at and self.size:   # après la première image
                cursor_at = now + 1 / 60
                pos, shape = inputs.normalize_cursor(*winapi.cursor_pos(), rect), winapi.cursor_shape()
                if (pos, shape) != self.cursor:
                    self.cursor = (pos, shape)
                    self.emit({"type": "cursor", "x": pos[0] if pos else None, "y": pos[1] if pos else None, "shape": shape})
            self._mark_late(now, self.seq - self.acked >= self.max_pending() or self._jammed())
            self._watch_block()
            self._regulate(now)
            if self._late():            # le téléphone n'a pas fini : on attend, la prochaine capture sera la plus récente
                if now < motion_until + 2:
                    motion_until = now + HOLD      # une vidéo ralentie par le réseau reste une vidéo : sinon chaque capture espacée partirait en grosse image nette, ce qui aggrave tout
                jam = jam or self._jammed()
                self.wake.clear()
                self.wake.wait(0.005)
                self.telemetry.waited += (time.perf_counter() - now) * 1000
                continue
            if now < due:
                rest = due - now
                if rest > 0.003:
                    time.sleep(min(rest - 0.0015, 0.008))   # le réveil de Windows est imprécis (≈1 ms de retard) : on s'arrête un peu avant
                continue                                    # et on tourne à vide le dernier instant : indispensable pour tenir 120 images/s
            img = self.prefetch.take(rect)
            if self.prefetch.slow_ms:
                self.telemetry.stalled, self.prefetch.slow_ms = self.telemetry.stalled + self.prefetch.slow_ms, 0.0
            if img is not None and now >= black_at:   # image entièrement noire (vidéo protégée contre la capture, fenêtre vide) : à signaler
                black_at = now + 0.5
                if img[::8, ::8, :3].any():
                    self.dark_since = None
                elif self.dark_since is None:
                    self.dark_since = now
            if img is None:
                rest = SETTLE + min(0.3, (self._cost() or 0.0) / 2)   # réseau lent : on s'assure un peu plus longtemps que ça ne bouge plus
                if draft is not None and now - changed_at > (FILM_SETTLE if now < film_until and now - inputs.last_input > 2 else rest) and (not self._busy() or now - changed_at > 1.5):   # la légère d'abord arrivée, puis la nette
                    self.t_cap = draft_t
                    self._jpeg(draft, self.still_quality)
                    draft = None
                    changes.clear()
                time.sleep(0.001 if now - changed_at < 2 else 0.006)
                continue
            due = max(due + 1 / self.fps, now)
            self.t_cap = draft_t = now_ms()
            changed_at = now
            frac = changed_fraction(prev, img)
            big, prev = frac >= MOTION_AREA, img
            if big:
                changes.append(now)
            elif frac > 0 and (now - inputs.last_input < 0.4 or frac >= SOFT_AREA or now < film_until):                                 # petite zone qui bouge pendant que le doigt agit (rectangle de sélection, fenêtre qu'on glisse) : c'est du mouvement ; un indicateur qui tourne seul, non
                small_changes.append(now)
                if len(small_changes) == MOTION_COUNT and now - small_changes[0] < MOTION_SPAN:
                    changes.extend(small_changes); small_changes.clear()
            resumed = now < film_until and len(changes) >= 2 and now - changes[-1] < 0.05 and changes[-1] - changes[-2] < 0.15   # la vidéo reprend après une pause : inutile d'attendre 5 grosses images
            resumed = resumed or (big and now < film_until and now - inputs.last_input > 2)   # film regardé sans toucher à l'écran : dès la première image
            if resumed or len(changes) == MOTION_COUNT and now - changes[0] < max(MOTION_SPAN, (MOTION_COUNT + 1) / self.fps):   # à 12 images/s, 5 changements demandent plus de 0,3 s
                if big or frac >= SOFT_AREA:
                    film_until = now + FILM_MEMORY
                motion_until = now + HOLD                  # vrai mouvement : on reste en vidéo même si ça ralentit un instant
            if jam and (big or frac >= SOFT_AREA):         # le réseau n'écoule pas les images nettes et ça bouge encore : la vidéo est 20 fois plus légère (l'attente a espacé les captures, on ne verra pas 5 changements rapprochés)
                motion_until, film_until = now + HOLD, now + FILM_MEMORY
            jam = False
            if now < motion_until:
                draft = img
                if self.enc is not None and not self.need_key and not self.renew and not real_change(vref, img):
                    continue                                  # même image qu'avant (bruit de capture) : rien à envoyer
                vref = img
                if not (self.video and self._video(img)):
                    self._jpeg(img, min(self.quality, 72))
            elif big:
                if self._light_first():
                    draft = img
                    self._light(img)
                else:
                    draft = None
                    self._jpeg(img, self.still_quality)
            elif now - small_at >= max(SMALL_EVERY, min(1.0, 1.5 * (self._cost() or 0.0))):            # petit élément isolé (curseur, indicateur) : image nette, mais pas plus de 4 par seconde
                draft, small_at = None, now
                self._jpeg(img, self.still_quality)
            else:
                draft = img                                # envoyée nette dès que ça se calme (ou au prochain créneau)
