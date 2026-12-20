"""Aide Tailscale : adresse du PC sur le réseau privé, nom DNS, certificat HTTPS."""
import json
import os
import shutil
import socket
import subprocess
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
