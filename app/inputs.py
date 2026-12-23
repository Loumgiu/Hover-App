"""Injection de souris et de clavier dans Windows (SendInput)."""
import ctypes
import time
from ctypes import wintypes

from .winapi import Rect, cursor_pos  # l'import garantit aussi que le DPI awareness est actif avant tout

_user32 = ctypes.windll.user32
ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


last_input = 0.0   # dernier envoi d'une action du téléphone (sert à savoir si un petit changement à l'écran vient de lui)


def _send(*inputs: INPUT) -> None:
    global last_input
    last_input = time.perf_counter()
    arr = (INPUT * len(inputs))(*inputs)
    _user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
    return i


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


# ---- Coordonnées ----

def map_point(nx: float, ny: float, rect: Rect) -> tuple[int, int]:
    """Point normalisé (0..1) dans l'image de la fenêtre -> pixel d'écran."""
    nx = min(max(nx, 0.0), 1.0)
    ny = min(max(ny, 0.0), 1.0)
    return (rect.left + min(int(nx * rect.width), rect.width - 1),
            rect.top + min(int(ny * rect.height), rect.height - 1))


def move_to(x: int, y: int) -> None:
    vx, vy = _user32.GetSystemMetrics(76), _user32.GetSystemMetrics(77)  # SM_X/YVIRTUALSCREEN
    vw, vh = _user32.GetSystemMetrics(78), _user32.GetSystemMetrics(79)
    ax = round((x - vx) * 65535 / max(vw - 1, 1))
    ay = round((y - vy) * 65535 / max(vh - 1, 1))
    _send(_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay))


_BUTTONS = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)}


def click(x: int, y: int, button: str = "left", count: int = 1) -> None:
    down, up = _BUTTONS.get(button, _BUTTONS["left"])
    move_to(x, y)
    for _ in range(max(1, min(count, 2))):
        _send(_mouse(down), _mouse(up))


def button_down(x: int, y: int, button: str = "left") -> None:
    move_to(x, y)
    _send(_mouse(_BUTTONS.get(button, _BUTTONS["left"])[0]))


def button_up(x: int, y: int, button: str = "left") -> None:
    move_to(x, y)
    _send(_mouse(_BUTTONS.get(button, _BUTTONS["left"])[1]))


def scroll(x: int, y: int, notches: float) -> None:
    """notches > 0 : vers le haut (comme une molette)."""
    move_to(x, y)
    _send(_mouse(MOUSEEVENTF_WHEEL, data=int(notches * 120)))


# ---- Mode Trackpad : le curseur se déplace en relatif, les clics partent de sa position ----

def clamp_point(x: int, y: int, rect: Rect) -> tuple[int, int]:
    """Ramène un point d'écran dans la fenêtre (le curseur ne sort jamais de la fenêtre pilotée)."""
    return (min(max(x, rect.left), rect.left + rect.width - 1),
            min(max(y, rect.top), rect.top + rect.height - 1))


def relative_target(cx: int, cy: int, dx: float, dy: float, rect: Rect) -> tuple[int, int]:
    """Nouvelle position du curseur après un déplacement de (dx, dy) pixels, bornée à la fenêtre."""
    return clamp_point(cx + round(dx), cy + round(dy), rect)


def normalize_cursor(x: int, y: int, rect: Rect) -> tuple[float, float] | None:
    """Position d'écran -> (0..1) dans la fenêtre, ou None si le curseur est dehors."""
    if not (rect.left <= x < rect.left + rect.width and rect.top <= y < rect.top + rect.height):
        return None
    return (x - rect.left) / rect.width, (y - rect.top) / rect.height


def cursor_in(rect: Rect) -> tuple[int, int]:
    """Position actuelle du curseur, ramenée dans la fenêtre si besoin (déplacé pour de vrai)."""
    x, y = cursor_pos()
    cx, cy = clamp_point(x, y, rect)
    if (cx, cy) != (x, y):
        move_to(cx, cy)
    return cx, cy


_carry = {"x": 0.0, "y": 0.0, "at": None}   # fractions de pixel pas encore appliquées


def move_relative(dx: float, dy: float, rect: Rect) -> tuple[int, int]:
    """Déplace le pointeur. Les fractions de pixel sont reportées au geste suivant : arrondir à chaque petit mouvement
    l'aurait laissé en retard sur celui du téléphone (un doigt lent ne le faisait jamais avancer)."""
    x, y = cursor_in(rect)
    if _carry["at"] != (x, y):   # quelqu'un d'autre a bougé la souris, ou clic : on repart de zéro
        _carry.update(x=0.0, y=0.0)
    tx, ty = dx + _carry["x"], dy + _carry["y"]
    nx, ny = relative_target(x, y, tx, ty, rect)
    _carry.update(x=tx - (nx - x) if nx not in (rect.left, rect.left + rect.width - 1) else 0.0,
                  y=ty - (ny - y) if ny not in (rect.top, rect.top + rect.height - 1) else 0.0, at=(nx, ny))
    if (nx, ny) != (x, y):
        move_to(nx, ny)
    return nx, ny


# ---- Clavier ----

_VK = {"backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
       "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
       "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E,
       "win": 0x5B}
_VK.update({f"f{n}": 0x6F + n for n in range(1, 13)})
_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B}


def vk_code(name: str) -> int | None:
    name = name.lower()
    if name in _VK:
        return _VK[name]
    if len(name) == 1:
        v = _user32.VkKeyScanW(ord(name))
        return None if v == -1 else v & 0xFF
    return None


def _vk_input(vk: int, up: bool) -> INPUT:
    flags = (KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0) | (KEYEVENTF_KEYUP if up else 0)
    return _key(vk=vk, flags=flags)


def hotkey(keys: list[str]) -> bool:
    """Combinaison : appuie sur toutes les touches dans l'ordre, puis les relâche à l'envers."""
    codes = [vk_code(k) for k in keys]
    if not codes or any(c is None for c in codes):
        return False
    _send(*[_vk_input(c, False) for c in codes], *[_vk_input(c, True) for c in reversed(codes)])
    return True


def type_text(text: str) -> None:
    """Saisie de texte Unicode (accents, emoji) sans dépendre de la disposition du clavier.
    Envoyée par petits paquets espacés : certaines applis (nouveau Bloc-notes) perdent des touches sinon."""
    chunk: list[INPUT] = []
    for ch in text:
        if ch == "\n":
            chunk += [_vk_input(0x0D, False), _vk_input(0x0D, True)]
        else:
            data = ch.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = int.from_bytes(data[i:i + 2], "little")
                chunk += [_key(scan=unit, flags=KEYEVENTF_UNICODE),
                          _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
        if len(chunk) >= 16:
            _send(*chunk)
            chunk = []
            time.sleep(0.012)
    if chunk:
        _send(*chunk)
