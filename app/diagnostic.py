"""Rapport de diagnostic à copier-coller : tout ce qu'il faut pour comprendre un souci de fluidité, rien de personnel."""
import platform
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_gpus = {"at": -1e9, "names": []}


def version() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip() or "inconnue"
    except OSError:
        return "développement"


def windows_name() -> str:
    """« Windows 11 (build 26300) » : platform.platform() répond « Windows-10 » même sur Windows 11."""
    try:
        build = int(platform.version().split(".")[2])
    except (IndexError, ValueError):
        return platform.platform()
    return f"Windows {11 if build >= 22000 else 10} (build {build})"


def graphics_cards() -> list[str]:
    """Cartes graphiques et version du pilote (gardé en mémoire : l'appel prend une seconde)."""
    if time.monotonic() - _gpus["at"] > 600:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + ' (pilote ' + $_.DriverVersion + ')' }"],
                               capture_output=True, text=True, timeout=15, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _gpus["names"] = [x.strip() for x in r.stdout.splitlines() if x.strip()]
        except (OSError, subprocess.TimeoutExpired):
            _gpus["names"] = []
        _gpus["at"] = time.monotonic()
    return _gpus["names"]


# Dernier filet : même si une information sensible se glissait dans le rapport, elle n'en sortirait pas.
_SECRETS = [
    (re.compile(r"(token|session|pin|code|x-token|x-session)\s*[=:]\s*\S+", re.I), r"\1=***"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<adresse>"),
    (re.compile(r"\b[A-Za-z0-9_\-]{24,}\b"), "<masqué>"),
    (re.compile(r"[A-Za-z]:\\Users\\[^\\\s]+", re.I), r"C:\\Users\\<utilisateur>"),
]


def scrub(text: str, addresses: bool = True) -> str:
    for rx, rep in _SECRETS:
        if addresses or "<adresse>" != rep:   # les versions de pilote ressemblent à des adresses : la ligne des cartes graphiques les garde
            text = rx.sub(rep, text)
    return text


ROUTES = {"direct": "Tailscale, liaison directe", "peer_relay": "Tailscale, relais personnel", "relay": "Tailscale, relais partagé (plus lent)",
          "offline": "Tailscale, téléphone hors ligne", "unknown": "inconnu", "wifi": "Wi-Fi local (non chiffré)", "local": "ce PC"}


def _net_line(net: dict | None) -> str:
    """Ce que le test réseau de Tailscale dit sur la possibilité d'une liaison directe (sans relais)."""
    if not net:
        return "Test réseau Tailscale : en cours ou indisponible (réessaie dans une minute)"
    nat = {True: "facile (favorable à la liaison directe)", False: "stricte (la liaison passera souvent par un relais)", None: "inconnue"}[net.get("nat_easy")]
    near = f", relais le plus proche : {net['nearest']}" + (f" ({net['nearest_ms']:.0f} ms)" if net.get("nearest_ms") is not None else "") if net.get("nearest") else ""
    return (f"Test réseau Tailscale (il y a {net.get('age_min', '?')} min) : UDP {'autorisé' if net.get('udp') else 'BLOQUÉ' if net.get('udp') is False else 'inconnu'}, "
            f"routeur {nat}, ouverture de port automatique : {net.get('portmap') or 'non'}{near}")


def report(app_info: dict, stream: dict, tailscale: dict) -> str:
    """app_info : versions côté téléphone ; stream : dernières mesures et choix du moteur ; tailscale : état, trajet, échéance."""
    f = lambda v, unit="": "—" if v is None else f"{v}{unit}"
    days = tailscale.get("days")
    lines = [
        "=== Diagnostic Hover ===",
        f"Hover (PC) : {version()}",
        f"Interface : {f(app_info.get('ui'))}   Application Android : {f(app_info.get('apk'))}",
        f"Windows : {windows_name()}",
        "\0Cartes graphiques : " + (" ; ".join(graphics_cards()) or "non détectées"),
        "",
        f"Capture : {f(stream.get('capture'))}",
        f"Encodeur : {f(stream.get('encoder'))}",
        "Liaison vidéo : " + ("UDP (" + str((stream.get("udp") or {}).get("sent", 0)) + " images envoyées, " + str((stream.get("udp") or {}).get("dropped", 0)) + " jetées)" if (stream.get("udp") or {}).get("on") else "standard (WebSocket)"),
        f"Régulation de la qualité : {(stream.get('regul') or {}).get('profile', '–')}, niveau {(stream.get('regul') or {}).get('level', '–')} sur {((stream.get('regul') or {}).get('levels') or 1) - 1}",
        f"Trajet : {ROUTES.get(tailscale.get('kind'), 'inconnu')}   Tailscale : {f(tailscale.get('state'))}",
        "Clé Tailscale de ce PC : " + ("n'expire pas (ou inconnue)" if days is None else f"expire dans {days} jours"),
        _net_line(tailscale.get("net")),
        "",
        "Dernières mesures" + ("" if stream.get("age") is None else f" (relevées il y a {stream['age']} s)") + (" : aucune, ouvre d'abord une fenêtre du PC" if not stream.get("fps") and stream.get("fps") != 0 else " :"),
        f"  cadence {f(stream.get('fps'))} / cible {f(stream.get('target'))} images/s, ignorées {f(stream.get('skipped'))}/s, débit {f(stream.get('kbps'), ' kbit/s')}",
        f"  PC : capture {f(stream.get('grab'), ' ms')} + encodage {f(stream.get('encode'), ' ms')}, transit {f(stream.get('transit'), ' ms')}, téléphone : décodage {f(stream.get('decode'), ' ms')} + affichage {f(stream.get('show'), ' ms')}",
        *_stutter_lines(stream),
        f"  total {f(stream.get('total'), ' ms')}, gigue {f(stream.get('jitter'), ' ms')}, aller-retour réseau {f(stream.get('rtt'), ' ms')}",
    ]
    return "\n".join(scrub(x[1:], addresses=False) if x.startswith("\0") else scrub(x) for x in lines)


def _stutter_lines(stream: dict) -> list[str]:
    g = stream.get("ecarts")
    if not g or not stream.get("mouvement"):
        return []
    n = stream["mouvement"]
    names = {"cap": "au PC (capture)", "rx": "sur le réseau", "show": "sur l'écran du téléphone"}
    parts = [f"{names[k]} {v[0]} / {v[1]} / {v[2]}" for k, v in g.items()]
    return [f"  À-coups (écarts de plus de 50 / 100 / 250 ms entre deux images, sur {n} images en mouvement) : " + " ; ".join(parts)]
