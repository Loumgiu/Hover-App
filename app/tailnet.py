"""Aide Tailscale : adresse du PC sur le réseau privé, nom DNS, certificat HTTPS."""
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

CERT_DIR = Path(__file__).resolve().parent.parent / ".certs"
_DEFAULT_CLI = r"C:\Program Files\Tailscale\tailscale.exe"


class TailscaleError(RuntimeError):
    pass


def find_cli() -> str | None:
    return shutil.which("tailscale") or (_DEFAULT_CLI if os.path.exists(_DEFAULT_CLI) else None)


def _run(cli: str, *args: str, timeout: int = 30) -> str:
    try:
        r = subprocess.run([cli, *args], capture_output=True, text=True, timeout=timeout, encoding="utf-8",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TailscaleError(f"Tailscale injoignable : {e}") from e
    if r.returncode != 0:
        raise TailscaleError((r.stderr or r.stdout).strip() or f"code {r.returncode}")
    return r.stdout


def parse_ipv4(output: str) -> str | None:
    for line in output.splitlines():
        parts = line.strip().split(".")
        if len(parts) == 4 and all(p.isdigit() and int(p) < 256 for p in parts) and parts[0] == "100":
            return line.strip()
    return None


def parse_dns_name(status_json: str) -> str | None:
    try:
        name = json.loads(status_json).get("Self", {}).get("DNSName", "")
    except ValueError:
        return None
    return name.rstrip(".") or None


def get_ip(cli: str) -> str:
    ip = parse_ipv4(_run(cli, "ip", "-4"))
    if not ip:
        raise TailscaleError("Tailscale n'a pas d'adresse : es-tu connecté (tailscale up) ?")
    return ip


def state(cli: str | None) -> str:
    """« absent », « off » (installé mais pas connecté) ou « on »."""
    if not cli:
        return "absent"
    try:
        return "on" if json.loads(_run(cli, "status", "--json", timeout=8)).get("BackendState") == "Running" else "off"
    except (TailscaleError, ValueError, AttributeError):
        return "off"


def open_app() -> bool:
    """Ouvre la fenêtre Tailscale de ce PC, pour s'y connecter."""
    cli = find_cli()
    app = Path(cli).with_name("tailscale-ipn.exe") if cli else None
    if not app or not app.exists():
        return False
    subprocess.Popen([str(app)], close_fds=True)
    return True


def get_dns_name(cli: str) -> str | None:
    return parse_dns_name(_run(cli, "status", "--json"))


def ensure_cert(cli: str, dns_name: str, directory: Path = CERT_DIR) -> tuple[str, str]:
    """Demande (ou renouvelle) le certificat HTTPS de ce PC ; renvoie (certificat, clé)."""
    directory.mkdir(exist_ok=True)
    cert, key = directory / f"{dns_name}.crt", directory / f"{dns_name}.key"
    _run(cli, "cert", "--cert-file", str(cert), "--key-file", str(key), dns_name, timeout=120)
    return str(cert), str(key)


def choose_host(host_arg: str, tailscale_only: bool, ts_ip: str | None) -> str:
    """Adresse d'écoute : seulement Tailscale si demandé (refus s'il est indisponible), sinon celle choisie."""
    if tailscale_only:
        if not ts_ip:
            raise TailscaleError("--tailscale-only demandé mais Tailscale n'est pas disponible.")
        return ts_ip
    return host_arg


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # n'envoie rien : sert à connaître l'interface utilisée
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---- Qualité de la liaison et échéance de la clé (lecture prudente : un champ absent ou un format différent ne casse rien) ----
_TAILNET = ipaddress.ip_network("100.64.0.0/10")
_cache = {"at": -1e9, "data": None}
_lock = threading.Lock()


def read_status(cli: str | None, ttl: float = 5.0) -> dict | None:
    """État complet de Tailscale (gardé quelques secondes : l'appel coûte une fraction de seconde)."""
    if not cli:
        return None
    with _lock:
        if time.monotonic() - _cache["at"] > ttl:
            try:
                data = json.loads(_run(cli, "status", "--json", timeout=8))
            except (TailscaleError, ValueError):
                data = None
            _cache["at"], _cache["data"] = time.monotonic(), data if isinstance(data, dict) else None
        return _cache["data"]


def peer_path(status: dict | None, ip: str) -> str:
    """Comment un appareil du réseau privé nous joint : « direct », « peer_relay » (relais perso), « relay » (relais partagé),
    « offline » ou « unknown »."""
    try:
        if not status or status.get("BackendState") not in (None, "Running"):
            return "unknown"
        for peer in (status.get("Peer") or {}).values():
            if ip in (peer.get("TailscaleIPs") or []):
                if peer.get("CurAddr"):
                    return "direct"
                if not peer.get("Online", True):
                    return "offline"
                if peer.get("Active") is False:   # au repos, « Relay » n'indique que le relais de rattachement : rien à en conclure
                    return "unknown"
                if peer.get("PeerRelay"):
                    return "peer_relay"
                return "relay" if peer.get("Relay") else "unknown"
    except (AttributeError, TypeError):
        pass
    return "unknown"


def route_kind(client_host: str, status: dict | None) -> dict:
    """Nature du trajet d'un téléphone : {"kind": ..., "encrypted": ...}. Seul le réseau privé chiffre vraiment."""
    try:
        ip = ipaddress.ip_address(client_host)
    except ValueError:
        return {"kind": "unknown", "encrypted": False}
    if ip.is_loopback:
        return {"kind": "local", "encrypted": False}
    if ip in _TAILNET:
        return {"kind": peer_path(status, client_host), "encrypted": True}
    return {"kind": "wifi", "encrypted": False}


def key_expiry(status: dict | None) -> datetime | None:
    try:
        raw = (status or {}).get("Self", {}).get("KeyExpiry")
        if not raw or str(raw).startswith("0001"):
            return None
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None


def key_days_left(status: dict | None, now: datetime | None = None) -> int | None:
    """Jours avant l'expiration de la clé de ce PC, ou None si elle n'expire pas (ou inconnu)."""
    exp = key_expiry(status)
    if exp is None:
        return None
    return (exp - (now or datetime.now(timezone.utc))).days


# ---- Test réseau de Tailscale (« netcheck ») : le PC peut-il être joint en direct, sans relais ? ----
_net = {"at": None, "data": None, "running": False}
NET_TTL = 30 * 60


def parse_netcheck(text: str) -> dict | None:
    """Résumé du rapport texte de « tailscale netcheck » (sans aucune adresse)."""
    if "Report:" not in text:
        return None
    out = {"udp": None, "nat_easy": None, "portmap": None, "nearest": None, "nearest_ms": None}
    for raw in text.split("Report:", 1)[1].splitlines():
        line = raw.strip().lstrip("*").strip()
        key, _, val = line.partition(":")
        val = val.strip()
        if key == "UDP":
            out["udp"] = val == "true"
        elif key == "MappingVariesByDestIP":
            out["nat_easy"] = {"false": True, "true": False}.get(val)
        elif key == "PortMapping":
            out["portmap"] = val or None
        elif key == "Nearest DERP":
            out["nearest"] = val or None
        elif out["nearest"] and out["nearest_ms"] is None and line.startswith("- "):   # première ligne de la liste des latences : la plus proche
            ms = line.split(":", 1)[1].strip().split("ms")[0] if ":" in line else ""
            try:
                out["nearest_ms"] = float(ms)
            except ValueError:
                pass
    return out


def _netcheck_run(cli: str) -> None:
    try:
        r = subprocess.run([cli, "netcheck"], capture_output=True, text=True, timeout=30, encoding="utf-8",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = parse_netcheck(r.stdout)   # la sortie d'erreur (journal) contient des adresses : jamais lue
    except (OSError, subprocess.TimeoutExpired):
        data = None
    _net.update(at=time.time(), data=data, running=False)


def netcheck_cached(cli: str | None) -> dict | None:
    """Dernier résultat connu (avec son âge en minutes) ; relance la mesure en arrière-plan si elle est ancienne. Ne bloque jamais."""
    if not cli:
        return None
    stale = _net["at"] is None or time.time() - _net["at"] > NET_TTL
    if stale and not _net["running"]:
        _net["running"] = True
        threading.Thread(target=_netcheck_run, args=(cli,), daemon=True, name="netcheck").start()
    d = _net["data"]
    return {**d, "age_min": round((time.time() - _net["at"]) / 60)} if d and _net["at"] else None
