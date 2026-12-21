"""Déverrouillage à distance de l'écran de connexion Windows (aide lancée en SYSTEM, séparée de Hover).

Un programme normal ne voit ni ne commande l'écran de verrouillage : Windows le réserve au système. Cette aide tourne donc en
SYSTEM, dans la session de l'écran, et n'écoute que sur 127.0.0.1 : seul Hover, sur ce PC, lui parle (avec une clé secrète lue
dans un fichier). Elle ne fait quelque chose que si l'écran est réellement verrouillé (écran de verrouillage ou de connexion) :
jamais sur le bureau normal ni sur une fenêtre d'autorisation (UAC).

Le code Windows, s'il est mémorisé, est chiffré par Windows pour cette machine (DPAPI) dans un dossier réservé au système.
Deux modes : --launcher (tâche planifiée SYSTEM : relance l'aide dans la session de l'écran), --serve (l'aide elle-même).
"""
import ctypes
import hmac
import io
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes as wt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = 2
PORT = 8765
DATA = Path(os.environ.get("HOVER_UNLOCK_DIR") or Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "HoverUnlock")
KEY_FILE, SECRET_FILE = DATA / "key", DATA / "vault" / "secret.bin"   # « vault » : dossier fermé aux utilisateurs

# ---------------------------------------------------------------- Windows (ctypes) -- chargé seulement sous Windows
if os.name == "nt":
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    g32 = ctypes.WinDLL("gdi32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    uenv = ctypes.WinDLL("userenv", use_last_error=True)
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    H = ctypes.c_void_p
    k32.GetCurrentProcess.restype = H
    k32.CloseHandle.argtypes = [H]
    k32.WaitForSingleObject.argtypes = [H, wt.DWORD]
    k32.LocalFree.argtypes = [H]
    u32.OpenInputDesktop.restype = H
    u32.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    u32.GetThreadDesktop.restype = H
    u32.SetThreadDesktop.argtypes = [H]
    u32.CloseDesktop.argtypes = [H]
    u32.GetUserObjectInformationW.argtypes = [H, ctypes.c_int, H, wt.DWORD, ctypes.POINTER(wt.DWORD)]
    u32.GetDC.restype = H
    u32.GetDC.argtypes = [H]
    u32.ReleaseDC.argtypes = [H, H]
    g32.CreateCompatibleDC.restype = H
    g32.CreateCompatibleDC.argtypes = [H]
    g32.CreateCompatibleBitmap.restype = H
    g32.CreateCompatibleBitmap.argtypes = [H, ctypes.c_int, ctypes.c_int]
    g32.SelectObject.restype = H
    g32.SelectObject.argtypes = [H, H]
    g32.BitBlt.argtypes = [H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, ctypes.c_int, ctypes.c_int, wt.DWORD]
    g32.GetDIBits.argtypes = [H, H, wt.UINT, wt.UINT, H, H, wt.UINT]
    g32.DeleteObject.argtypes = [H]
    g32.DeleteDC.argtypes = [H]
    adv.OpenProcessToken.argtypes = [H, wt.DWORD, ctypes.POINTER(H)]
    adv.DuplicateTokenEx.argtypes = [H, wt.DWORD, H, ctypes.c_int, ctypes.c_int, ctypes.POINTER(H)]
    adv.SetTokenInformation.argtypes = [H, ctypes.c_int, H, wt.DWORD]
    uenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(H), H, wt.BOOL]


    class _BIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                    ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("biXPels", wt.LONG), ("biYPels", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImp", wt.DWORD)]


    class _KBD(ctypes.Structure):
        _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


    class _MOUSE(ctypes.Structure):
        _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


    class _IN_UNION(ctypes.Union):
        _fields_ = [("ki", _KBD), ("mi", _MOUSE)]


    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("u", _IN_UNION)]


    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


    class _STARTUPINFO(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR), ("dwX", wt.DWORD), ("dwY", wt.DWORD),
                    ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD), ("dwXCount", wt.DWORD), ("dwYCount", wt.DWORD), ("dwFill", wt.DWORD), ("dwFlags", wt.DWORD),
                    ("wShow", wt.WORD), ("cbReserved2", wt.WORD), ("lpReserved2", H), ("hStdIn", H), ("hStdOut", H), ("hStdErr", H)]


    class _PROCINFO(ctypes.Structure):
        _fields_ = [("hProcess", H), ("hThread", H), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


# ---------------------------------------------------------------- touches
VK = {"enter": 0x0D, "space": 0x20, "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "shift": 0x10, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27}


def plan_text(text: str, vk_scan) -> list[tuple]:
    """Transforme un texte en suite d'actions ('vk', code, maj_ctrl_alt) ou ('uni', caractère). vk_scan(c) -> (code, état) ou None."""
    steps = []
    for ch in text:
        found = vk_scan(ch)
        if found and found[0] not in (-1, 0xFF):
            steps.append(("vk", found[0], found[1]))
        else:
            steps.append(("uni", ch))
    return steps


# ---------------------------------------------------------------- bureau d'entrée, capture, saisie
class Desk:
    """Accès à l'écran de verrouillage : tout se fait en rejoignant, pour la durée de l'appel, le bureau qui reçoit les touches."""

    def __init__(self):
        if os.name == "nt":
            u32.SetProcessDPIAware()

    class _Joined:
        def __enter__(self_):
            self_.old = u32.GetThreadDesktop(k32.GetCurrentThreadId())
            self_.new = u32.OpenInputDesktop(0, False, 0x10000000)
            if not self_.new or not u32.SetThreadDesktop(self_.new):
                raise OSError("bureau d'entrée inaccessible")
            self_.name = self_.desktop_name()
            return self_

        def desktop_name(self_) -> str:
            buf = ctypes.create_unicode_buffer(256)
            need = wt.DWORD()
            u32.GetUserObjectInformationW(self_.new, 2, buf, ctypes.sizeof(buf), ctypes.byref(need))
            return buf.value

        def __exit__(self_, *a):
            if self_.old:
                u32.SetThreadDesktop(self_.old)
            if self_.new:
                u32.CloseDesktop(self_.new)

    def desktop(self) -> str:
        try:
            with self._Joined() as d:
                return d.name
        except OSError:
            return ""

    def frame(self, max_w: int = 1280, quality: int = 60) -> bytes:
        from PIL import Image
        with self._Joined():
            w, h = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
            dc = u32.GetDC(None)
            mem, bmp = g32.CreateCompatibleDC(dc), g32.CreateCompatibleBitmap(dc, w, h)
            old = g32.SelectObject(mem, bmp)
            try:
                g32.BitBlt(mem, 0, 0, w, h, dc, 0, 0, 0x00CC0020 | 0x40000000)
                hdr = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
                buf = (ctypes.c_ubyte * (w * h * 4))()
                g32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(hdr), 0)
            finally:
                g32.SelectObject(mem, old)
                g32.DeleteObject(bmp)
                g32.DeleteDC(mem)
                u32.ReleaseDC(None, dc)
        img = Image.frombuffer("RGB", (w, h), bytes(buf), "raw", "BGRX", 0, 1)
        if w > max_w:
            img = img.resize((max_w, round(h * max_w / w)))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=quality)
        return out.getvalue()

    @staticmethod
    def _send(*items):
        arr = (_INPUT * len(items))(*items)
        u32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))

    @staticmethod
    def _key(vk=0, scan=0, flags=0):
        i = _INPUT(1)
        i.u.ki = _KBD(vk, scan, flags, 0, 0)
        return i

    def _tap_vk(self, vk: int, mods: int = 0):
        order = [m for bit, m in ((1, 0x10), (2, 0x11), (4, 0x12)) if mods & bit]
        scan = u32.MapVirtualKeyW(vk, 0)
        ext = 0x1 if vk in (0x26, 0x28, 0x25, 0x27) else 0
        self._send(*[self._key(m, u32.MapVirtualKeyW(m, 0)) for m in order], self._key(vk, scan, ext), self._key(vk, scan, ext | 2),
                   *[self._key(m, u32.MapVirtualKeyW(m, 0), 2) for m in reversed(order)])

    def type_text(self, text: str):
        with self._Joined():
            u32.VkKeyScanW.restype = ctypes.c_short
            for step in plan_text(text, lambda c: ((r & 0xFF), (r >> 8) & 7) if (r := u32.VkKeyScanW(ord(c))) != -1 else None):
                if step[0] == "vk":
                    self._tap_vk(step[1], step[2])
                else:
                    data = step[1].encode("utf-16-le")   # un caractère hors du plan de base compte pour deux unités
                    for unit in (int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)):
                        self._send(self._key(0, unit, 4), self._key(0, unit, 6))
                time.sleep(0.012)

    def press(self, name: str):
        with self._Joined():
            self._tap_vk(VK[name])

    def click(self, fx: float, fy: float):
        with self._Joined():
            w, h = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
            u32.SetCursorPos(int(fx * w), int(fy * h))
            for flag in (0x2, 0x4):
                i = _INPUT(0)
                i.u.mi = _MOUSE(0, 0, 0, flag, 0, 0)
                self._send(i)
                time.sleep(0.04)


def logonui_running(session: int) -> bool:
    out = subprocess.run(["tasklist", "/fi", "imagename eq LogonUI.exe", "/fi", f"sessionid eq {session}", "/fo", "csv", "/nh"],
                         capture_output=True, text=True, creationflags=0x08000000).stdout
    return "LogonUI.exe" in out


def locked_now(desk_name: str, logonui: bool) -> bool:
    """Verrouillé = le bureau qui reçoit les touches est celui de Windows (Winlogon) ET l'écran de verrouillage ou de connexion est affiché
    (une fenêtre d'autorisation UAC est aussi sur Winlogon, mais sans LogonUI : on n'y touche jamais)."""
    return desk_name.lower() == "winlogon" and logonui


# ---------------------------------------------------------------- secret (DPAPI machine)
def protect(data: bytes) -> bytes:
    blob_in = _BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_ubyte)))
    blob_out = _BLOB()
    if not crypt.CryptProtectData(ctypes.byref(blob_in), "Hover", None, None, None, 0x5, ctypes.byref(blob_out)):   # UI interdite + clé de la machine
        raise OSError("chiffrement impossible")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        k32.LocalFree(blob_out.pbData)


def unprotect(data: bytes) -> bytes:
    blob_in = _BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_ubyte)))
    blob_out = _BLOB()
    if not crypt.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):
        raise OSError("déchiffrement impossible")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        k32.LocalFree(blob_out.pbData)


class Vault:
    def __init__(self, path: Path = SECRET_FILE, enc=None, dec=None):
        self.path, self.enc, self.dec = path, enc or protect, dec or unprotect

    def has(self) -> bool:
        return self.path.exists()

    def store(self, text: str):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(self.enc(text.encode("utf-8")))

    def forget(self):
        self.path.unlink(missing_ok=True)

    def read(self) -> str:
        return self.dec(self.path.read_bytes()).decode("utf-8")


# ---------------------------------------------------------------- serveur local
class Service:
    """Les règles : rien ne se passe si l'écran n'est pas verrouillé. Séparé du réseau pour être testable."""

    def __init__(self, desk, vault, session: int, logonui=logonui_running):
        self.desk, self.vault, self.session, self.logonui = desk, vault, session, logonui
        self._cache = (0.0, False)

    def locked(self) -> bool:
        now = time.monotonic()
        if now - self._cache[0] > 0.7:
            name = self.desk.desktop()
            self._cache = (now, locked_now(name, self.logonui(self.session)) if name else False)
        return self._cache[1]

    def state(self) -> dict:
        return {"version": VERSION, "locked": self.locked(), "has_secret": self.vault.has()}

    def need_locked(self):
        if not self.locked():
            raise PermissionError("L'écran n'est pas verrouillé")

    def unlock_with_secret(self):
        self.need_locked()
        if not self.vault.has():
            raise KeyError("Aucun code mémorisé")
        self.desk.press("shift")   # sort l'écran de verrouillage de sa veille : le champ du code apparaît
        time.sleep(1.2)
        self.desk.type_text(self.vault.read())
        self.desk.press("enter")


def make_handler(service: Service, key: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):   # jamais de journal : les requêtes peuvent contenir un code
            pass

        def _reply(self, code: int, body: bytes = b"{}", ctype: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._reply(code, json.dumps(obj).encode())

        def _auth(self) -> bool:
            if not hmac.compare_digest(self.headers.get("x-key", ""), key):
                self._json(401, {"detail": "clé refusée"})
                return False
            return True

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(min(n, 4096)) or b"{}") if n else {}

        def do_GET(self):
            if not self._auth():
                return
            u = urlparse(self.path)
            try:
                if u.path == "/state":
                    return self._json(200, service.state())
                if u.path == "/frame":
                    service.need_locked()
                    q = parse_qs(u.query)
                    return self._reply(200, service.desk.frame(min(1920, int(q.get("w", ["1280"])[0])), 60), "image/jpeg")
            except PermissionError as e:
                return self._json(409, {"detail": str(e)})
            except Exception:
                return self._json(500, {"detail": "erreur"})
            self._json(404, {"detail": "inconnu"})

        def do_POST(self):
            if not self._auth():
                return
            try:
                body, path = self._body(), urlparse(self.path).path
                if path == "/secret":
                    text = str(body.get("text", ""))
                    if not 1 <= len(text) <= 128:
                        return self._json(400, {"detail": "code vide ou trop long"})
                    service.vault.store(text)
                elif path == "/forget":
                    service.vault.forget()
                elif path == "/unlock":
                    service.unlock_with_secret()
                elif path == "/type":
                    service.need_locked()
                    service.desk.type_text(str(body.get("text", ""))[:128])
                elif path == "/press":
                    service.need_locked()
                    if body.get("key") not in VK:
                        return self._json(400, {"detail": "touche inconnue"})
                    service.desk.press(body["key"])
                elif path == "/click":
                    service.need_locked()
                    service.desk.click(min(1.0, max(0.0, float(body.get("x", 0)))), min(1.0, max(0.0, float(body.get("y", 0)))))
                else:
                    return self._json(404, {"detail": "inconnu"})
                self._json(200, {"ok": True})
            except PermissionError as e:
                self._json(409, {"detail": str(e)})
            except KeyError as e:
                self._json(404, {"detail": str(e).strip("'")})
            except Exception:
                self._json(500, {"detail": "erreur"})
    return Handler


def serve():
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    session = ctypes.c_ulong()
    k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(Service(Desk(), Vault(), session.value), key))
    srv.daemon_threads = True
    srv.serve_forever()


# ---------------------------------------------------------------- lanceur (tâche SYSTEM, session 0)
def _spawn_in_session(session: int, cmdline: str):
    tok, dup, env = H(), H(), H()
    adv.OpenProcessToken(k32.GetCurrentProcess(), 0xF01FF, ctypes.byref(tok))
    adv.DuplicateTokenEx(tok, 0x2000000, None, 2, 1, ctypes.byref(dup))
    sid = wt.DWORD(session)
    adv.SetTokenInformation(dup, 12, ctypes.byref(sid), ctypes.sizeof(sid))
    uenv.CreateEnvironmentBlock(ctypes.byref(env), dup, False)
    si = _STARTUPINFO()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = "winsta0\\default"
    pi = _PROCINFO()
    adv.CreateProcessAsUserW.argtypes = [H, wt.LPCWSTR, wt.LPWSTR, H, H, wt.BOOL, wt.DWORD, H, wt.LPCWSTR, ctypes.POINTER(_STARTUPINFO), ctypes.POINTER(_PROCINFO)]
    ok = adv.CreateProcessAsUserW(dup, None, cmdline, None, None, False, 0x400 | 0x08000000, env, None, ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        raise OSError(ctypes.get_last_error())
    k32.CloseHandle(pi.hThread)
    return pi.hProcess


def launcher():
    """Garde une aide en vie dans la session de l'écran : relancée si elle s'arrête ou si la session change."""
    child, current = None, None
    while True:
        session = k32.WTSGetActiveConsoleSessionId()
        if session != 0xFFFFFFFF and (child is None or session != current or k32.WaitForSingleObject(child, 0) == 0):
            if child:
                k32.CloseHandle(child)
            try:
                child, current = _spawn_in_session(session, f'"{sys.executable}" "{Path(__file__).resolve()}" --serve'), session
            except OSError:
                child = None
        time.sleep(3)


if __name__ == "__main__":
    if "--launcher" in sys.argv:
        launcher()
    elif "--serve" in sys.argv:
        serve()
