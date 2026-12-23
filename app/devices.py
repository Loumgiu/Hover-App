"""Téléphones associés : chacun a sa propre clé, créée dans sa puce de sécurité. Le PC ne garde que la partie publique.

Association : le PC affiche un code de 60 bits (QR ou saisie), valable 10 minutes et une seule fois. Il ne circule jamais sur le
réseau : le téléphone prouve qu'il le connaît (HMAC sur sa clé publique), et le PC fait de même dans sa réponse.
Connexion : le PC envoie un défi aléatoire à usage unique, le téléphone le signe (après l'empreinte) et reçoit un accès temporaire.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

FILE = Path(__file__).resolve().parent.parent / ".devices.json"
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # sans I, L, O, U : rien à confondre en recopiant
PAIR_TOTAL = 50   # essais, tous appareils confondus
PAIR_SECONDS, PAIR_TRIES, NONCE_SECONDS, ACCESS_SECONDS, MAX_DEVICES = 600, 5, 60, 12 * 3600, 20


class PairError(ValueError):
    pass


def mac(code: str, *parts: str) -> str:
    return hmac.new(code.encode(), "|".join(parts).encode(), hashlib.sha256).hexdigest()


def load_public(b64: str) -> ec.EllipticCurvePublicKey:
    try:
        key = serialization.load_der_public_key(base64.b64decode(b64, validate=True))
    except Exception as e:
        raise PairError("Clé illisible") from e
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise PairError("Type de clé refusé")
    return key


class Devices:
    def __init__(self, path: Path = FILE, clock=time.monotonic):
        self.path, self.clock = path, clock
        self.pairing: dict | None = None            # {"code", "until", "tries"}
        self.nonces: dict[str, tuple[str, float]] = {}
        self.access: dict[str, list] = {}           # accès temporaire -> [téléphone, expiration, empreinte vérifiée ?]
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.items: list[dict] = data.get("devices", [])
        self.legacy: bool = data.get("legacy", True)   # l'ancien accès par jeton (lien) est-il encore accepté ?

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"legacy": self.legacy, "devices": self.items}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def find(self, device_id: str) -> dict | None:
        return next((d for d in self.items if d["id"] == device_id), None)

    # ---- Association ----
    def start_pairing(self) -> str:
        code = "".join(secrets.choice(ALPHABET) for _ in range(12))
        self.pairing = {"code": code, "until": self.clock() + PAIR_SECONDS, "tries": {}, "total": 0}
        return code

    def pairing_left(self) -> int:
        if self.pairing and self.clock() >= self.pairing["until"]:
            self.pairing = None
        return max(1, round(self.pairing["until"] - self.clock())) if self.pairing else 0

    def cancel_pairing(self) -> None:
        self.pairing = None

    def pair(self, name: str, pub: str, bio: bool, proof: str, source: str = "") -> tuple[dict, str]:
        if not self.pairing_left():
            raise PairError("Code expiré ou déjà utilisé : affiche un nouveau code sur le PC.")
        code, tries = self.pairing["code"], self.pairing["tries"]
        if tries.get(source, 0) >= PAIR_TRIES:   # un appareil qui devine au hasard ne bloque pas les autres
            raise PairError("Trop d'essais depuis cet appareil.")
        if not hmac.compare_digest(mac(code, "pair", pub, "1" if bio else "0", name).encode(), str(proof).encode()):
            tries[source] = tries.get(source, 0) + 1
            self.pairing["total"] += 1
            if self.pairing["total"] >= PAIR_TOTAL:
                self.pairing = None
            raise PairError("Code incorrect.")
        load_public(pub)
        if len(self.items) >= MAX_DEVICES:
            raise PairError("Trop de téléphones associés : retires-en un sur le PC.")
        self.pairing = None
        label = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:60] or "Téléphone"
        device = {"id": secrets.token_urlsafe(12), "name": label, "pub": pub, "bio": bool(bio), "created": int(time.time()), "seen": None}
        self.items.append(device)
        self._save()
        return device, mac(code, "paired", device["id"])

    def remove(self, device_id: str) -> bool:
        device = self.find(device_id)
        if device is None:
            return False
        self.items.remove(device)
        self.access = {t: a for t, a in self.access.items() if a[0] != device_id}
        self._save()
        return True

    def set_legacy(self, on: bool) -> None:
        self.legacy = bool(on)
        self._save()

    # ---- Connexion ----
    def challenge(self, device_id: str) -> str | None:
        if self.find(device_id) is None:
            return None
        now = self.clock()
        self.nonces = dict(list((n, v) for n, v in self.nonces.items() if v[1] > now)[-99:])
        nonce = secrets.token_urlsafe(32)
        self.nonces[nonce] = (device_id, now + NONCE_SECONDS)
        return nonce

    def login(self, device_id: str, nonce: str, signature: str) -> tuple[str, bool] | None:
        """Renvoie (accès temporaire, empreinte vérifiée ?) ou None. Un défi ne sert qu'une fois, même raté."""
        owner, until = self.nonces.pop(nonce, (None, 0))
        device = self.find(device_id)
        if device is None or owner != device_id or self.clock() > until:
            return None
        try:
            load_public(device["pub"]).verify(base64.b64decode(signature), f"hover-login|{device_id}|{nonce}".encode(), ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError):
            return None
        token = secrets.token_urlsafe(32)
        self.access = {t: a for t, a in self.access.items() if a[1] > self.clock()}
        self.access[token] = [device_id, self.clock() + ACCESS_SECONDS, device["bio"]]
        device["seen"] = int(time.time())
        self._save()
        return token, device["bio"]

    def logout(self, token: str | None) -> None:
        self.access.pop(token or "", None)

    def valid(self, token: str | None) -> bool:
        a = self.access.get(token or "")
        if a is None or self.clock() > a[1]:
            self.access.pop(token or "", None)
            return False
        a[1] = self.clock() + ACCESS_SECONDS   # prolongé tant que le téléphone s'en sert
        return True

    def unlocked(self, token: str | None) -> bool:
        """L'empreinte (ou le code du téléphone) vaut le PIN."""
        return self.valid(token) and self.access[token][2]
