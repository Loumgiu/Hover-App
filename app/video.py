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
from .winapi import Rect

log = logging.getLogger("uvicorn.error")

JPEG, DELTA, KEY = 0, 1, 2          # premier octet de chaque image (protocole v=2), suivi du numéro d'image sur 4 octets
MAX_PENDING = 5                     # images envoyées et pas encore affichées par le téléphone
PENDING_TIMEOUT = 0.7               # accusé de réception perdu : on repart quand même
MOTION_COUNT, MOTION_SPAN = 5, 0.30  # 5 changements en 0,3 s = mouvement soutenu
SETTLE = 0.20                       # calme nécessaire avant l'image nette
CHECK_EVERY = 0.5                   # écran calme : contrôle par l'ancienne capture, au cas où la carte graphique ne signale rien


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
        if not self.gpu or time.monotonic() < self.retry_at or not _gpu_owner.acquire(blocking=False):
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
            self.retry_at = time.monotonic() + 2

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

    def grab(self, rect: Rect) -> np.ndarray | None:
        """Nouvelle image BGRA, ou None si rien n'a changé (ou fenêtre hors de l'écran)."""
        now = time.monotonic()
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


# ---- Encodage vidéo ----
def codec_string(data: bytes) -> str | None:
    """Nom du codec pour le navigateur (« avc1.42002a »), lu dans l'en-tête SPS de la première image."""
    i = data.find(b"\x00\x00\x01")
    while i >= 0 and i + 6 < len(data):
        if data[i + 3] & 0x1F == 7:
            return "avc1." + data[i + 4:i + 7].hex()
        i = data.find(b"\x00\x00\x01", i + 3)
    return None


class H264:
    """Encodeur sans délai : une image entre, une image sort. Carte graphique d'abord, processeur à défaut."""

    def __init__(self, width: int, height: int, sharp: bool, fps: int, names=("h264_nvenc", "libx264")):
        import av
        self.av, self.width, self.height, self.ctx = av, width, height, None
        rate = 40_000_000 if sharp else 15_000_000
        for name in names:
            nv = name == "h264_nvenc"
            try:
                c = av.CodecContext.create(name, "w")
                c.width, c.height, c.pix_fmt = width, height, "bgr0" if nv else "yuv420p"
                c.time_base, c.framerate, c.gop_size, c.max_b_frames = fractions.Fraction(1, 1_000_000), fps, 100_000, 0
                c.bit_rate = rate // 2
                common = {"maxrate": str(rate), "bufsize": str(rate // 8), "profile": "baseline"}   # sans images réordonnées : le téléphone affiche chaque image dès son arrivée
                c.options = {**common, **({"preset": "p3", "tune": "ull", "rc": "vbr", "cq": "21" if sharp else "27", "zerolatency": "1", "delay": "0"} if nv
                                          else {"preset": "ultrafast", "tune": "zerolatency", "crf": "20" if sharp else "26"})}
                if not nv:
                    c.colorspace, c.color_range = 6, 1   # BT.601, comme les JPEG
                c.open()
                self.ctx, self.name = c, name
                return
            except Exception as e:
                log.info("[flux] encodeur %s indisponible (%s)", name, e)
        raise RuntimeError("aucun encodeur H.264")

    def encode(self, img: np.ndarray) -> tuple[bytes, bool]:
        f = self.av.VideoFrame.from_ndarray(img, format="bgra")
        f = f.reformat(self.width, self.height, self.ctx.pix_fmt, **({} if self.ctx.pix_fmt == "bgr0" else {"dst_colorspace": "ITU601"}))
        f.pts, f.time_base = int(time.monotonic() * 1e6), self.ctx.time_base
        out = self.ctx.encode(f)
        return b"".join(bytes(p) for p in out), any(p.is_keyframe for p in out)


# ---- Flux ----
class Stream:
    def __init__(self, hwnd: int, emit, max_width: int, quality: int, fps: int = 120, v2: bool = False, video: bool = False, source: Source | None = None):
        self.hwnd, self.emit, self.max_width, self.quality, self.fps, self.v2, self.video = hwnd, emit, max_width, quality, fps, v2, video and v2
        self.source, self.enc, self.seq, self.acked, self.sent_at = source or Source(), None, 0, 0, 0.0
        self.stop, self.wake, self.need_key = threading.Event(), threading.Event(), False
        self.size, self.cursor, self.stats = None, "?", {JPEG: 0, DELTA: 0, KEY: 0}
        self.recent, self.best = deque(), 0   # meilleure cadence atteinte sur une seconde
        self.thread = threading.Thread(target=self._run, name=f"flux-{hwnd}", daemon=True)

    # appelés depuis le serveur
    def start(self): self.thread.start()

    def close(self):
        self.stop.set(); self.wake.set()

    def ack(self, n: int):
        self.acked = max(self.acked, min(int(n), self.seq)); self.wake.set()

    def key(self): self.need_key = True

    # fil du flux
    def _late(self) -> bool:
        return self.seq - self.acked >= MAX_PENDING and time.monotonic() - self.sent_at < PENDING_TIMEOUT

    def _send(self, kind: int, data: bytes):
        self.seq += 1
        self.sent_at = time.monotonic()
        self.stats[kind] += 1
        self.recent.append(self.sent_at)
        while self.sent_at - self.recent[0] > 1:
            self.recent.popleft()
        self.best = max(self.best, len(self.recent))
        self.emit(struct.pack(">BI", kind, self.seq) + data if self.v2 else data)

    def _geometry(self, size):
        if size != self.size:
            self.size = size
            self.emit({"type": "geometry", "width": size[0], "height": size[1]})

    def out_size(self, img) -> tuple[int, int]:   # dimensions paires : exigées par la vidéo, et identiques pour les deux formats
        w, h = capture.output_size(capture.Frame(b"", img.shape[1], img.shape[0]), self.max_width)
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
                self.enc = H264(*size, sharp=self.quality >= 80, fps=self.fps)
            if size == (img.shape[1] & ~1, img.shape[0] & ~1):
                img = np.ascontiguousarray(img[:size[1], :size[0]])
            data, key = self.enc.encode(img)
        except Exception as e:
            log.info("[flux] vidéo impossible, retour aux images (%s)", e)
            self.video, self.enc = False, None
            return False
        if not data:
            return True
        self._geometry(size)
        if key:
            self.emit({"type": "codec", "codec": codec_string(data) or "avc1.42002a"})
        self._send(KEY if key else DELTA, data)
        return True

    def _run(self):
        try:
            self._loop()
        except Exception:
            log.exception("[flux] arrêt inattendu")
        finally:
            self.source.close()
            log.info('[flux] fin : %d images nettes ou légères, %d images vidéo (%s), pointe à %d images/s', self.stats[JPEG],
                     self.stats[DELTA] + self.stats[KEY], getattr(self.enc, 'name', 'pas de vidéo'), self.best)
            self.emit(None)

    def _loop(self):
        changes, due, cursor_at, changed_at, draft, seen, told = deque(maxlen=MOTION_COUNT), 0.0, 0.0, time.monotonic(), None, False, False
        while not self.stop.is_set():
            rect = winapi.get_rect(self.hwnd)
            if rect is None:
                if not winapi.window_exists(self.hwnd):
                    self.emit({"type": "closed"})
                    return
                if seen and not told:   # réduite pendant l'affichage : le téléphone revient à l'accueil
                    told = True
                    self.emit({"type": "minimized"})
                self.stop.wait(0.3)
                continue
            seen, told, now = True, False, time.monotonic()
            if now >= cursor_at and self.size:   # après la première image
                cursor_at = now + 1 / 60
                pos = inputs.normalize_cursor(*winapi.cursor_pos(), rect)
                if pos != self.cursor:
                    self.cursor = pos
                    self.emit({"type": "cursor", "x": pos[0] if pos else None, "y": pos[1] if pos else None})
            if self._late():            # le téléphone n'a pas fini : on attend, la prochaine capture sera la plus récente
                self.wake.clear()
                self.wake.wait(0.005)
                continue
            if now < due:
                time.sleep(min(due - now, 0.008))
                continue
            img = self.source.grab(rect)
            if img is None:
                if draft is not None and now - changed_at > SETTLE:
                    self._jpeg(draft, self.quality)
                    draft = None
                    changes.clear()
                time.sleep(0.001 if now - changed_at < 2 else 0.006)
                continue
            due = max(due + 1 / self.fps, now)
            changed_at = now
            changes.append(now)
            if len(changes) == MOTION_COUNT and now - changes[0] < MOTION_SPAN:
                draft = img
                if not (self.video and self._video(img)):
                    self._jpeg(img, min(self.quality, 72))
            else:
                draft = None
                self._jpeg(img, self.quality)
