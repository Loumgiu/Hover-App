"""Réveil d'un PC en veille depuis un autre PC du même réseau (« Wake-on-LAN »).

Un PC endormi n'est plus joignable, même par Tailscale. Le téléphone s'adresse donc à un autre PC Hover resté allumé (le portable
à la maison) et c'est lui qui envoie le « paquet magique » sur le réseau local. Un PC se désigne par son « code de réveil »
(nom + adresses physiques), à copier depuis ses réglages et à coller dans ceux de l'autre PC.
"""
import ipaddress
import json
import re
import socket
import threading
import time
from pathlib import Path

import psutil

STORE = Path(__file__).resolve().parent.parent / ".wake.json"
PREFIX = "hover-reveil:"
_lock = threading.Lock()
_last: dict[str, float] = {}


def normalize_mac(text: str) -> str | None:
    digits = re.sub(r"[^0-9a-fA-F]", "", text or "")
    if len(digits) != 12 or int(digits, 16) in (0, (1 << 48) - 1):
        return None
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)).lower()


def own_macs() -> list[str]:
    """Adresses physiques des cartes réseau actives de ce PC (câble ou Wi-Fi), sans Tailscale, VPN ni cartes virtuelles."""
    stats, found = psutil.net_if_stats(), []
    for name, addrs in psutil.net_if_addrs().items():
        st = stats.get(name)
        if not st or not st.isup or re.search(r"loopback|tailscale|vethernet|virtual|vmware|vpn|bluetooth|wsl|hyper-v|tap", name, re.I):
            continue
        has_lan_ip = any(a.family == socket.AF_INET and ipaddress.ip_address(a.address).is_private and not a.address.startswith("169.254.")
                         and ipaddress.ip_address(a.address) not in ipaddress.ip_network("100.64.0.0/10") for a in addrs)
        mac = next((normalize_mac(a.address) for a in addrs if a.family == psutil.AF_LINK), None)
        if mac and has_lan_ip and mac not in found:
            found.append(mac)
    return found


def make_code(name: str | None = None, macs: list[str] | None = None) -> str:
    name = re.sub(r"[^\w .-]", "", name or socket.gethostname())[:40] or "PC"
    return PREFIX + name + ":" + ",".join(macs if macs is not None else own_macs())


def parse_code(code: str) -> dict | None:
    m = re.fullmatch(re.escape(PREFIX) + r"([\w .-]{1,40}):([0-9a-fA-F:,.-]+)", (code or "").strip())
    macs = [normalize_mac(x) for x in m.group(2).split(",")] if m else []
    if not m or not macs or not all(macs) or len(macs) > 4:
        return None
    return {"name": m.group(1).strip(), "macs": macs}


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(mac.replace(":", ""))
    return b"\xff" * 6 + raw * 16


def broadcast_addresses() -> list[str]:
    """Adresse de diffusion de chaque réseau local de ce PC, plus l'adresse de diffusion générale."""
    out = ["255.255.255.255"]
    for addrs in psutil.net_if_addrs().values():
        for a in addrs:
            if a.family != socket.AF_INET or not a.netmask or a.address.startswith(("127.", "169.254.")):
                continue
            ip = ipaddress.ip_address(a.address)
            if ip in ipaddress.ip_network("100.64.0.0/10"):
                continue   # Tailscale : pas de diffusion
            b = str(ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False).broadcast_address)
            if b not in out:
                out.append(b)
    return out


def send_magic(macs: list[str]) -> int:
    """Envoie le paquet magique (ports 9 et 7) par chaque réseau local. Renvoie le nombre d'envois réussis."""
    sent = 0
    for local in [a for a in _local_ips()] or [""]:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if local:
                s.bind((local, 0))
            for b in broadcast_addresses():
                for mac in macs:
                    for port in (9, 7):
                        try:
                            s.sendto(magic_packet(mac), (b, port))
                            sent += 1
                        except OSError:
                            pass
        finally:
            s.close()
    return sent


def _local_ips() -> list[str]:
    ips = []
    for addrs in psutil.net_if_addrs().values():
        for a in addrs:
            if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")) and ipaddress.ip_address(a.address) not in ipaddress.ip_network("100.64.0.0/10"):
                ips.append(a.address)
    return ips


def load() -> list[dict]:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
        return [t for t in data if isinstance(t, dict) and t.get("name") and t.get("macs")]
    except (OSError, ValueError):
        return []


def add(code: str) -> dict:
    target = parse_code(code)
    if not target:
        raise ValueError("Ce code de réveil n'est pas valide : copie-le depuis les réglages de l'autre PC")
    if set(target["macs"]) & set(own_macs()):
        raise ValueError("C'est le code de ce PC : colle celui d'un autre PC")
    with _lock:
        targets = [t for t in load() if t["name"] != target["name"]] + [target]
        STORE.write_text(json.dumps(targets), encoding="utf-8")
    return target


def remove(name: str) -> None:
    with _lock:
        STORE.write_text(json.dumps([t for t in load() if t["name"] != name]), encoding="utf-8")


def wake(name: str) -> int:
    target = next((t for t in load() if t["name"] == name), None)
    if not target:
        raise KeyError(name)
    if time.monotonic() - _last.get(name, -1e9) < 3:   # un doigt qui insiste ne doit pas inonder le réseau
        return 0
    _last[name] = time.monotonic()
    return send_magic(target["macs"])
