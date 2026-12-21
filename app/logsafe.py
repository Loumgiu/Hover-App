"""Masque les secrets avant qu'une ligne n'arrive dans le journal (jetons, sessions, codes, preuves d'association)."""
import re

_QUERY = re.compile(r"(?i)([?&](?:token|session|code|pin|nonce|sig|mac|pub|c)=)[^&\s\"']*")
_HEADER = re.compile(r"(?i)\b(x-token|x-session|authorization|cookie)(\s*[=:]\s*)(?:(?:bearer|basic)\s+)?[^\s,;\"']+")


def mask(text: str) -> str:
    """« …/ws/12?token=abc&session=def&v=2 » devient « …/ws/12?token=***&session=***&v=2 »."""
    return _HEADER.sub(r"\1\2***", _QUERY.sub(r"\1***", text))


def mask_file(path: str) -> None:
    """Nettoie un ancien journal (écrit avant ce masquage)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            old = f.read()
        new = mask(old)
        if new != old:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
    except OSError:
        pass
