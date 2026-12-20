"""Capture d'un rectangle d'écran, puis encodage JPEG. Deux étapes séparées pour pouvoir les faire en parallèle :
pendant qu'une image est réduite et compressée, la suivante est déjà en cours de capture."""
import io
import threading
from dataclasses import dataclass

import mss
from PIL import Image

from .winapi import Rect

_local = threading.local()


_generation = 0


def refresh() -> None:
    """À appeler quand la géométrie des écrans change (rotation) : les instances mss gardent l'ancienne liste d'écrans."""
    global _generation
    _generation += 1


def generation() -> int:
    return _generation


def _sct():
    # mss n'est pas partageable entre threads : une instance par thread (recréée après un changement d'écran)
    if getattr(_local, "gen", None) != _generation or not hasattr(_local, "sct"):
        _local.sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        _local.gen = _generation
    return _local.sct


@dataclass(frozen=True)
class Frame:
    bgra: bytes     # pixels bruts BGRA de l'écran
    width: int
    height: int

    def same_as(self, other: "Frame | None") -> bool:
        """Comparaison exacte octet par octet. S'arrête à la première différence : quasi instantanée quand
        l'écran bouge, environ 1 ms quand il est identique (contre ~7 ms pour un hachage)."""
        return (other is not None and self.width == other.width and self.height == other.height
                and self.bgra == other.bgra)


def clamp_to_screen(rect: Rect) -> Rect | None:
    """Réduit le rectangle à la zone d'écran virtuelle (tous écrans)."""
    mon = _sct().monitors[0]
    left = max(rect.left, mon["left"])
    top = max(rect.top, mon["top"])
    right = min(rect.left + rect.width, mon["left"] + mon["width"])
    bottom = min(rect.top + rect.height, mon["top"] + mon["height"])
    if right <= left or bottom <= top:
        return None
    return Rect(left, top, right - left, bottom - top)


def grab_raw(rect: Rect) -> Frame | None:
    """Capture brute (sans encodage), ou None si le rectangle est hors de l'écran."""
    clamped = clamp_to_screen(rect)
    if clamped is None:
        return None
    shot = _sct().grab({"left": clamped.left, "top": clamped.top, "width": clamped.width, "height": clamped.height})
    return Frame(bytes(shot.bgra), shot.width, shot.height)


def output_size(frame: Frame, max_width: int) -> tuple[int, int]:
    if frame.width > max_width:
        return max_width, max(1, round(frame.height * max_width / frame.width))
    return frame.width, frame.height


def encode(frame: Frame, max_width: int = 1600, quality: int = 85, size: tuple[int, int] | None = None) -> tuple[bytes, tuple[int, int]]:
    """Réduit (si besoin) et compresse en JPEG. Renvoie (jpeg, (largeur, hauteur))."""
    img = Image.frombuffer("RGB", (frame.width, frame.height), frame.bgra, "raw", "BGRX", 0, 1)
    size = size or output_size(frame, max_width)
    if size != (frame.width, frame.height):
        img = img.resize(size, Image.BICUBIC if quality >= 80 else Image.BILINEAR)   # BICUBIC : bien plus net sur du texte réduit ; BILINEAR : plus rapide, en mouvement
    buf = io.BytesIO()
    # qualité haute : couleurs non sous-échantillonnées (4:4:4), sinon le texte coloré bave
    img.save(buf, "JPEG", quality=quality, subsampling=0 if quality >= 80 else 2)
    return buf.getvalue(), size
