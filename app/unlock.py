"""Côté Hover : parle à l'aide de déverrouillage (SYSTEM) installée sur ce PC, uniquement par 127.0.0.1."""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

PORT = 8765
DATA = Path(os.environ.get("HOVER_UNLOCK_DIR") or Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "HoverUnlock")
KEY_FILE = DATA / "key"
EXPECTED_VERSION = 2


class Unavailable(Exception):
    """L'aide n'est pas installée ou ne répond pas."""


class Refused(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


def _key() -> str:
    try:
        return KEY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        raise Unavailable("Le déverrouillage à distance n'est pas activé sur ce PC")


def call(method: str, path: str, body: dict | None = None, raw: bool = False, timeout: float = 6):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"x-key": _key(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail", "")
        except ValueError:
            detail = ""
        raise Refused(e.code, detail or "Refusé")
    except (urllib.error.URLError, OSError):
        raise Unavailable("L'aide de déverrouillage ne répond pas (redémarre le PC ou relance l'activation)")
    return data if raw else json.loads(data or b"{}")


def state() -> dict:
    """{'available': bool, 'locked': bool, 'has_secret': bool}. Jamais d'erreur : pas installé = indisponible."""
    try:
        s = call("GET", "/state", timeout=2)
        return {"available": True, "locked": bool(s["locked"]), "has_secret": bool(s["has_secret"]), "outdated": s.get("version", 0) < EXPECTED_VERSION}
    except (Unavailable, Refused):
        return {"available": False, "locked": False, "has_secret": False, "outdated": False}
