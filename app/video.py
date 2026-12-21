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
SETTLE = 0.20                       # calme nécessaire avant l'image nette
MOTION_AREA = 0.03                  # part de l'image qui doit changer pour compter comme mouvement (en dessous : curseur clignotant, petit indicateur…)
HOLD = 0.5                          # une fois en mode vidéo, on y reste ce temps après le dernier mouvement : pas d'aller-retour vidéo/net sur une pause brève
SMALL_EVERY = 0.25                  # petits changements isolés : une image nette au plus toutes les 0,25 s
CHECK_EVERY = 0.5                   # écran calme : contrôle par l'ancienne capture, au cas où la carte graphique ne signale rien


def real_change(a: np.ndarray | None, b: np.ndarray, area: float = 0.0004) -> bool:
    """Vrai changement d'image ? Une lecture vidéo dans un navigateur redonne souvent l'image presque identique (bruit de ±1 sur quelques pixels) :
    l'envoyer double le débit et rend la cadence irrégulière. Seuls comptent les pixels qui changent d'au moins 7 niveaux."""
    if a is None or a.shape != b.shape:
        return True
    d = np.subtract(a[::2, ::2, :3], b[::2, ::2, :3], dtype=np.int16)
    return float((np.abs(d) > 6).any(axis=2).mean()) >= area


def changed_fraction(a: np.ndarray | None, b: np.ndarray) -> float:
    """Part de l'image qui a changé entre deux captures (comparaison sur un point sur quatre : assez fin pour mesurer une surface)."""
    if a is None or a.shape != b.shape:
        return 1.0
    return float(np.any(a[::4, ::4, :3] != b[::4, ::4, :3], axis=2).mean())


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
            try:
                img = self.source.grab(rect)
            except Exception:
                log.exception("[flux] capture interrompue")
                img = None
                self.stop.wait(0.05)
            if img is None:
                time.sleep(0.0005)
                continue
            last = time.perf_counter()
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

    def __init__(self, width: int, height: int, sharp: bool, fps: int, names=None, rate_scale: float = 1.0, codec: str = "h264", max_rate: float | None = None):
        import av
        names = names or {"av1": ("av1_nvenc", "av1_amf", "av1_qsv"), "hevc": ("hevc_nvenc", "hevc_amf", "hevc_qsv")}.get(codec, ("h264_nvenc", "h264_amf", "h264_qsv", "libx264"))
        self.av, self.width, self.height, self.ctx, self.codec = av, width, height, None, codec
        rate = int((30_000_000 if sharp else 12_000_000) * rate_scale)
        if max_rate:
            rate = max(800_000, min(rate, int(max_rate)))   # plafond mesuré sur la liaison : un débit au-dessus de ce que le réseau écoule ne fait que créer du retard
        for name in names:
            nv = name.endswith("_nvenc")
            try:
                c = av.CodecContext.create(name, "w")
                c.width, c.height, c.pix_fmt = width, height, "bgr0" if nv else "nv12" if name.endswith("_qsv") else "yuv420p"
                c.time_base, c.framerate, c.gop_size, c.max_b_frames = fractions.Fraction(1, 1_000_000), fps, 100_000, 0
                capped = bool(max_rate) or rate_scale < 1.0   # réseau limité : débit constant strict (la qualité constante ne respecte pas le plafond)
                c.bit_rate = rate if capped else rate // 2
                common = {"maxrate": str(rate), "bufsize": str(rate // 8), **({"profile": "baseline"} if codec == "h264" else {})}   # sans images réordonnées : le téléphone affiche chaque image dès son arrivée
                if nv:
                    extra = {"preset": "p3", "tune": "ull", **({"rc": "cbr"} if capped else {"rc": "vbr", "cq": "24" if sharp else "29"}), "zerolatency": "1", "delay": "0"}   # les images fixes restent nettes (JPEG) : en mouvement, un peu moins de débit ne se voit pas
                elif name == "libx264":
                    extra = {"preset": "ultrafast", "tune": "zerolatency", "crf": "20" if sharp else "26"}
                else:
                    extra = LOW_LATENCY.get(name, {})
                c.options = {**common, **extra}
                if not nv:
                    c.colorspace, c.color_range = 6, 1   # BT.601, comme les JPEG
                c.open()
                self.ctx, self.name = c, name
                return
            except Exception as e:
                log.info("[flux] encodeur %s indisponible (%s)", name, e)
        raise RuntimeError(f"aucun encodeur {codec}")

    def encode(self, img: np.ndarray) -> tuple[bytes, bool]:
        f = None
        if self.ctx.pix_fmt == "bgr0" and img.shape == (self.height, self.width, 4) and img.flags.c_contiguous:
            try:   # la carte NVIDIA lit le BGRA tel quel : on copie l'image directement dans l'image à encoder (≈ 0,2 ms au lieu de 3)
                f = self.av.VideoFrame(self.width, self.height, "bgr0")
                f.planes[0].update(img.reshape(-1))
            except Exception:
                f = None
        if f is None:
            f = self.av.VideoFrame.from_ndarray(img, format="bgra")
            f = f.reformat(self.width, self.height, self.ctx.pix_fmt, **({} if self.ctx.pix_fmt == "bgr0" else {"dst_colorspace": "ITU601"}))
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
        self.calm = 0
        self.work_ms = 0.0   # durée de la dernière passe dans l'encodeur (ms)
        self.rate_cap: float | None = None   # débit maximal (bit/s) déduit de ce que le réseau a réellement écoulé quand il a pris du retard
        self.ts = ts and v2   # l'en-tête de chaque image porte aussi l'instant de capture : le téléphone s'en sert pour lisser la lecture
        self.source, self.enc, self.seq, self.acked, self.sent_at = source or Source(), None, 0, 0, 0.0
        self.stop, self.wake, self.need_key = threading.Event(), threading.Event(), False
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
        self.acked = max(self.acked, min(int(n), self.seq)); self.wake.set()

    def key(self): self.need_key = True

    def set_view(self, w: int) -> None:
        """Largeur d'affichage voulue par le téléphone, en pixels de son écran (zoom compris)."""
        w = max(240, min(int(w), 4000))
        if w != self.view_w:
            self.view_w, self.enc, self.need_key = w, None, True   # nouvelle taille : encodeur refait, et image complète renvoyée tout de suite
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

    def _late(self) -> bool:
        return self.seq - self.acked >= self.max_pending() and time.perf_counter() - self.sent_at < PENDING_TIMEOUT

    def _send(self, kind: int, data: bytes):
        self.seq += 1
        self.sent_at = time.perf_counter()
        t_enc = now_ms()
        self.telemetry.frame_sent(self.seq, self.t_cap or t_enc, t_enc, t_enc, len(data), self.work_ms if kind != JPEG else 0.0)
        self.stats[kind] += 1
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
        snap = self.telemetry.snapshot()
        before = self.regulator.level
        change = self.regulator.update(now, min(1.0, late / span), snap.get("transit"), sent)
        if change:
            if change[0] > before:      # le réseau n'a pas suivi : le débit qu'il a écoulé pendant ce temps est son plafond (on garde une marge de 30 %)
                cap = 0.7 * snap.get("kbps", 0) * 1000
                if cap > 0:
                    self.rate_cap = max(800_000, cap if self.rate_cap is None else min(self.rate_cap, cap))
            elif self.rate_cap is not None:      # ça va mieux : on relève le plafond par paliers
                self.rate_cap = None if self.rate_cap > 20_000_000 else self.rate_cap * 1.2
            self.apply_level(*change)
            self.calm = 0
        elif self.rate_cap is not None:       # plafond posé après un ralentissement : il remonte tout seul tant que le réseau suit (une coupure passagère ne doit pas brider la vidéo longtemps)
            self.calm = self.calm + 1 if late / span < 0.05 else 0
            if self.calm >= 4:
                self.calm = 0
                self.rate_cap = None if self.rate_cap * 1.5 > 20_000_000 else self.rate_cap * 1.5
                self.enc, self.need_key = None, True

    def apply_level(self, level: int, reason: str = "") -> None:
        lv = LEVELS[level]
        width, quality, fps = self.base
        self.width_scale, self.quality = lv.width, max(30, quality + lv.quality)
        self.still_quality = quality if level <= 2 else max(80, self.quality)   # l'image nette au repos garde sa qualité tant que le réseau n'est pas vraiment mauvais
        self.fps, self.rate_scale = (fps if lv.fps is None else min(fps, lv.fps)), lv.rate
        self.enc, self.need_key = None, True            # nouvel encodeur au bon débit, et image complète fraîche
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
        self._send(JPEG, data)

    def _video(self, img) -> bool:
        size = self.out_size(img)
        try:
            if self.enc is None or self.need_key or (self.enc.width, self.enc.height) != size:
                self.need_key, self.enc = False, None
                if self.hevc:
                    try:
                        self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps, rate_scale=self.rate_scale * 0.7, codec="hevc", max_rate=self.rate_cap)   # H.265 : ~30 % de débit en moins
                    except RuntimeError:
                        self.hevc = False
                        self.telemetry.event("H.265 indisponible sur cette carte : retour à H.264")
                if self.enc is None and self.av1:
                    try:
                        self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps, rate_scale=self.rate_scale * 0.7, codec="av1", max_rate=self.rate_cap)   # AV1 : ~30 % de débit en moins
                    except RuntimeError:
                        self.av1 = False
                        self.telemetry.event("AV1 indisponible sur cette carte : retour à H.264")
                if self.enc is None:
                    self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps, rate_scale=self.rate_scale, max_rate=self.rate_cap)
                if self.enc.name != self.last_encoder:
                    self.telemetry.event(f"encodeur {self.enc.name}")
                    self.last_encoder = self.enc.name
            if size == (img.shape[1] & ~1, img.shape[0] & ~1):
                img = np.ascontiguousarray(img[:size[1], :size[0]])
            t0 = time.perf_counter()
            data, key = self.enc.encode(img)
            self.work_ms = (time.perf_counter() - t0) * 1000
        except Exception as e:
            log.info("[flux] vidéo impossible, retour aux images (%s)", e)
            self.telemetry.event(f"vidéo abandonnée ({self.enc.name if self.enc else 'encodeur indisponible'}) : retour aux images")
            self.video, self.enc = False, None
            return False
        if not data:
            return True
        self._geometry(size)
        if key:
            self.emit({"type": "codec", "codec": AV1_CODEC if self.enc.codec == "av1" else HEVC_CODEC if self.enc.codec == "hevc" else codec_string(data) or "avc1.42002a"})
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
        changes, due, cursor_at, changed_at, draft, seen, told, draft_t = deque(maxlen=MOTION_COUNT), 0.0, 0.0, time.perf_counter(), None, False, False, 0.0
        black_at, prev, motion_until, small_at, vref = 0.0, None, 0.0, 0.0, None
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
            self._mark_late(now, self.seq - self.acked >= self.max_pending())
            self._regulate(now)
            if self._late():            # le téléphone n'a pas fini : on attend, la prochaine capture sera la plus récente
                if now < motion_until + 2:
                    motion_until = now + HOLD      # une vidéo ralentie par le réseau reste une vidéo : sinon chaque capture espacée partirait en grosse image nette, ce qui aggrave tout
                self.wake.clear()
                self.wake.wait(0.005)
                continue
            if now < due:
                rest = due - now
                if rest > 0.003:
                    time.sleep(min(rest - 0.0015, 0.008))   # le réveil de Windows est imprécis (≈1 ms de retard) : on s'arrête un peu avant
                continue                                    # et on tourne à vide le dernier instant : indispensable pour tenir 120 images/s
            img = self.prefetch.take(rect)
            if img is not None and now >= black_at:   # image entièrement noire (vidéo protégée contre la capture, fenêtre vide) : à signaler
                black_at = now + 0.5
                if img[::8, ::8, :3].any():
                    self.dark_since = None
                elif self.dark_since is None:
                    self.dark_since = now
            if img is None:
                if draft is not None and now - changed_at > SETTLE:
                    self.t_cap = draft_t
                    self._jpeg(draft, self.still_quality)
                    draft = None
                    changes.clear()
                time.sleep(0.001 if now - changed_at < 2 else 0.006)
                continue
            due = max(due + 1 / self.fps, now)
            self.t_cap = draft_t = now_ms()
            changed_at = now
            big, prev = changed_fraction(prev, img) >= MOTION_AREA, img
            if big:
                changes.append(now)
            if len(changes) == MOTION_COUNT and now - changes[0] < max(MOTION_SPAN, (MOTION_COUNT + 1) / self.fps):   # à 12 images/s, 5 changements demandent plus de 0,3 s
                motion_until = now + HOLD                  # vrai mouvement : on reste en vidéo même si ça ralentit un instant
            if now < motion_until:
                draft = img
                if self.enc is not None and not self.need_key and not real_change(vref, img):
                    continue                                  # même image qu'avant (bruit de capture) : rien à envoyer
                vref = img
                if not (self.video and self._video(img)):
                    self._jpeg(img, min(self.quality, 72))
            elif big:
                draft = None
                self._jpeg(img, self.still_quality)
            elif now - small_at >= SMALL_EVERY:            # petit élément isolé (curseur, indicateur) : image nette, mais pas plus de 4 par seconde
                draft, small_at = None, now
                self._jpeg(img, self.still_quality)
            else:
                draft = img                                # envoyée nette dès que ça se calme (ou au prochain créneau)
