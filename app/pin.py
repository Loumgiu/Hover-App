"""Code PIN (4 à 8 chiffres) en plus du jeton : haché avec scrypt, blocage après plusieurs erreurs, sessions en mémoire."""
import hashlib
import json
import re
import secrets
import time
from pathlib import Path

PIN_FILE = Path(__file__).resolve().parent.parent / ".pin"
_PIN_RE = re.compile(r"^\d{4,8}$")


def _hash(pin: str, salt: bytes) -> str:
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1).hex()


class PinGate:
    def __init__(self, path: Path = PIN_FILE, max_fails: int = 5, lock_seconds: int = 300,
                 session_ttl: int = 12 * 3600, clock=time.monotonic):
        self.path, self.max_fails, self.lock_seconds = path, max_fails, lock_seconds
        self.session_ttl, self.clock = session_ttl, clock
        self.fails = 0
        self.locked_until = 0.0
        self.sessions: dict[str, float] = {}

    @property
    def configured(self) -> bool:
        return self.path.exists()

    def set_pin(self, pin: str) -> None:
        if not _PIN_RE.match(pin):
            raise ValueError("Le PIN doit contenir de 4 à 8 chiffres.")
        salt = secrets.token_bytes(16)
        self.path.write_text(json.dumps({"salt": salt.hex(), "hash": _hash(pin, salt)}), encoding="utf-8")
        self.sessions.clear()

    def login(self, pin: str) -> tuple[str | None, int]:
        """Renvoie (session, 0) si le PIN est bon, sinon (None, secondes_de_blocage_restantes ou 0)."""
        now = self.clock()
        if now < self.locked_until:
            return None, int(self.locked_until - now) + 1
        ok = False
        if self.configured and isinstance(pin, str) and _PIN_RE.match(pin):
            data = json.loads(self.path.read_text(encoding="utf-8"))
            ok = secrets.compare_digest(_hash(pin, bytes.fromhex(data["salt"])), data["hash"])
        if not ok:
            self.fails += 1
            if self.fails >= self.max_fails:
                self.fails = 0
                self.locked_until = now + self.lock_seconds
                return None, self.lock_seconds
            return None, 0
        self.fails = 0
        session = secrets.token_urlsafe(24)
        self.sessions[session] = now + self.session_ttl
        return session, 0

    def is_valid(self, session: str | None) -> bool:
        """Sans PIN configuré, aucune session n'est exigée."""
        if not self.configured:
            return True
        exp = self.sessions.get(session or "")
        if exp is None or self.clock() > exp:
            self.sessions.pop(session or "", None)
            return False
        return True
