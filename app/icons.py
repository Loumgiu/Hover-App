"""Logos officiels des applications, tels que Windows les affiche (explorateur et menu Démarrer).

On demande l'image à l'interface de l'explorateur (IShellItemImageFactory) : pour un programme classique c'est l'icône
de l'exécutable (jusqu'à 256 px), pour une application du Store c'est son logo déclaré dans son manifeste.
Aucune image n'est devinée ni téléchargée. Le cache disque est recréé automatiquement sur un autre PC.
"""
import ctypes
import hashlib
import io
from ctypes import POINTER, WINFUNCTYPE, Structure, byref, c_int, c_long, c_ubyte, c_uint, c_ushort, c_void_p, c_wchar_p, windll
from pathlib import Path

from PIL import Image

CACHE_DIR = Path(__file__).resolve().parent.parent / ".icons_cache"
SIZE_PX = 128   # affiché à ~48 px sur le téléphone : 128 reste net sur écran haute densité sans peser

_SIIGBF_BIGGERSIZEOK, _SIIGBF_ICONONLY = 0x1, 0x4


class _GUID(Structure):
    _fields_ = [("a", c_uint), ("b", c_ushort), ("c", c_ushort), ("d", c_ubyte * 8)]


class _SIZE(Structure):
    _fields_ = [("cx", c_long), ("cy", c_long)]


class _BITMAPINFOHEADER(Structure):
    _fields_ = [("biSize", c_uint), ("biWidth", c_long), ("biHeight", c_long), ("biPlanes", c_ushort), ("biBitCount", c_ushort),
                ("biCompression", c_uint), ("biSizeImage", c_uint), ("biXPelsPerMeter", c_long), ("biYPelsPerMeter", c_long),
                ("biClrUsed", c_uint), ("biClrImportant", c_uint)]


def _guid(text: str) -> _GUID:
    import uuid
    u = uuid.UUID(text)
    g = _GUID()
    g.a, g.b, g.c = u.time_low, u.time_mid, u.time_hi_version
    for i, byte in enumerate(u.bytes[8:]):
        g.d[i] = byte
    return g


_IID_FACTORY = _guid("bcc18b79-ba16-442f-80c4-8a59c30c463b")   # IShellItemImageFactory
_shell32, _gdi32 = windll.shell32, windll.gdi32
_shell32.SHCreateItemFromParsingName.argtypes = [c_wchar_p, c_void_p, POINTER(_GUID), POINTER(c_void_p)]
_gdi32.GetDIBits.argtypes = [c_void_p, c_void_p, c_uint, c_uint, c_void_p, c_void_p, c_uint]
_gdi32.CreateCompatibleDC.restype = c_void_p
_gdi32.DeleteObject.argtypes = [c_void_p]
_gdi32.DeleteDC.argtypes = [c_void_p]


def _hbitmap_to_image(hbmp) -> Image.Image:
    """Convertit un HBITMAP 32 bits (avec transparence) en image PIL."""
    class _BITMAP(Structure):
        _fields_ = [("bmType", c_long), ("bmWidth", c_long), ("bmHeight", c_long), ("bmWidthBytes", c_long),
                    ("bmPlanes", c_ushort), ("bmBitsPixel", c_ushort), ("bmBits", c_void_p)]
    bm = _BITMAP()
    _gdi32.GetObjectW(c_void_p(hbmp), ctypes.sizeof(bm), byref(bm))
    w, h = bm.bmWidth, bm.bmHeight
    hdr = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)   # hauteur négative : de haut en bas
    buf = (c_ubyte * (w * h * 4))()
    dc = _gdi32.CreateCompatibleDC(None)
    try:
        _gdi32.GetDIBits(dc, c_void_p(hbmp), 0, h, buf, byref(hdr), 0)
    finally:
        _gdi32.DeleteDC(dc)
    img = Image.frombuffer("RGBA", (w, h), bytes(buf), "raw", "BGRA", 0, 1)
    if img.getchannel("A").getextrema() == (0, 0):   # certaines icônes n'ont pas de canal alpha utilisable
        img.putalpha(255)
    return img


def shell_image(parsing_name: str, size: int = 256) -> Image.Image | None:
    """Image officielle d'un élément du shell : chemin de fichier ou « shell:AppsFolder\\<AppID> »."""
    import pythoncom
    pythoncom.CoInitialize()
    ppv = c_void_p()
    if _shell32.SHCreateItemFromParsingName(parsing_name, None, byref(_IID_FACTORY), byref(ppv)) != 0 or not ppv.value:
        return None
    try:
        vtbl = ctypes.cast(ppv, POINTER(POINTER(c_void_p)))[0]
        get_image = WINFUNCTYPE(c_int, c_void_p, _SIZE, c_int, POINTER(c_void_p))(vtbl[3])
        release = WINFUNCTYPE(c_uint, c_void_p)(vtbl[2])
        hbmp = c_void_p()
        try:
            hr = get_image(ppv, _SIZE(size, size), _SIIGBF_BIGGERSIZEOK | _SIIGBF_ICONONLY, byref(hbmp))
            if hr != 0 or not hbmp.value:
                return None
            try:
                return _hbitmap_to_image(hbmp.value)
            finally:
                _gdi32.DeleteObject(hbmp)
        finally:
            release(ppv)
    except Exception:
        return None


def _to_png(img: Image.Image) -> bytes:
    bbox = img.getchannel("A").getbbox()
    if bbox:   # recadre les marges transparentes : le logo remplit sa case
        img = img.crop(bbox)
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    out = io.BytesIO()
    square.resize((SIZE_PX, SIZE_PX), Image.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()


def icon_key(source: str) -> str:
    return hashlib.sha1(source.lower().encode("utf-8")).hexdigest()[:16]


def get_icon(parsing_name: str) -> bytes | None:
    """PNG du logo (carré, SIZE_PX), avec cache disque ; None si Windows n'en fournit pas."""
    key = icon_key(parsing_name)
    f = CACHE_DIR / f"{key}.png"
    if f.exists():
        return f.read_bytes()
    img = shell_image(parsing_name)
    if img is None:
        return None
    data = _to_png(img)
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        f.write_bytes(data)
    except OSError:
        pass   # disque en lecture seule : on sert quand même l'image
    return data
