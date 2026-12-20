"""Jeton d'accès : variable d'environnement HOVER_TOKEN (ou l'ancienne REMOTEDESK_TOKEN), sinon fichier .token généré au 1er lancement."""
import os
import secrets
from pathlib import Path

TOKEN_FILE = Path(__file__).resolve().parent.parent / ".token"


def load_token() -> str:
    env = (os.environ.get("HOVER_TOKEN") or os.environ.get("REMOTEDESK_TOKEN") or "").strip()
    if env:
        return env
    if TOKEN_FILE.exists():
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(24)
    TOKEN_FILE.write_text(tok, encoding="utf-8")
    return tok


def check(candidate: str | None, expected: str) -> bool:
    return bool(candidate) and secrets.compare_digest(candidate.encode(), expected.encode())
