"""Mise à jour de Hover depuis la page publique : on cherche la dernière version, on vérifie le fichier, on l'installe en silence.

Sécurité : seul le dépôt public de Hover est interrogé, le fichier doit s'appeler Hover-Setup.exe, venir de ses publications
et avoir exactement l'empreinte sha256 annoncée par GitHub (et par les notes de la publication). Sinon rien n'est lancé.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "Loumgiu/Hover-App"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
ASSET = "Hover-Setup.exe"
STATE = ROOT / ".update.json"
CHECK_EVERY = 6 * 3600
_cache: dict = {"at": -1e9, "info": None}
_progress: dict = {"phase": "idle", "done": 0, "total": 0, "version": None, "error": None}   # phase : idle, download, verify, install, error
_run_lock = threading.Lock()


def parse_version(text: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def current_version() -> str | None:
    """Version installée ; None quand Hover tourne depuis le dossier du projet (pas d'installation à remplacer)."""
    try:
        v = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return v if parse_version(v) else None


def pick_release(release: dict) -> dict | None:
    """Extrait {version, url, sha256, notes} d'une publication GitHub, ou None si elle n'est pas sûre."""
    version = parse_version(release.get("tag_name", ""))
    if not version or release.get("draft") or release.get("prerelease"):
        return None
    asset = next((a for a in release.get("assets", []) if a.get("name") == ASSET), None)
    if not asset or not str(asset.get("browser_download_url", "")).startswith(DOWNLOAD_PREFIX):
        return None
    notes = release.get("body") or ""
    from_api = (asset.get("digest") or "").removeprefix("sha256:").lower()
    m = re.search(r"SHA-256[^:\n]*:\s*([0-9a-fA-F]{64})", notes)
    from_notes = m.group(1).lower() if m else ""
    hashes = {h for h in (from_api, from_notes) if re.fullmatch(r"[0-9a-f]{64}", h)}
    if len(hashes) != 1:   # aucune empreinte, ou deux empreintes différentes : on n'installe pas
        return None
    return {"version": ".".join(map(str, version)), "url": asset["browser_download_url"], "sha256": hashes.pop(),
            "size": asset.get("size") or 0, "notes": notes.split("SHA-256")[0].strip()[:600]}


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(**changes) -> None:
    STATE.write_text(json.dumps({**load_state(), **changes}), encoding="utf-8")


def _fetch_latest() -> dict | None:
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "Hover-updater"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return pick_release(json.load(r))


def check(force: bool = False) -> dict:
    """État de la mise à jour : version installée, dernière version, et si elle est plus récente."""
    cur = current_version()
    info = _cache["info"]
    error = None
    if force or time.monotonic() - _cache["at"] > CHECK_EVERY:
        try:
            info = _fetch_latest()
            _cache.update(at=time.monotonic(), info=info)
        except Exception as e:   # pas de réseau, limite GitHub atteinte… : on réessaiera
            error = "Impossible de joindre la page de Hover pour l'instant"
            _cache["at"] = time.monotonic() - CHECK_EVERY + 300   # nouvel essai dans 5 min
    newer = bool(info and cur and parse_version(info["version"]) > parse_version(cur))
    return {"current": cur or "développement", "installable": cur is not None, "latest": info["version"] if info else None,
            "available": newer, "notes": info["notes"] if newer else "", "size": info["size"] if newer else 0,
            "auto": bool(load_state().get("auto")), "error": error, "progress": dict(_progress)}


def download(info: dict, dest: Path) -> None:
    req = urllib.request.Request(info["url"], headers={"User-Agent": "Hover-updater"})
    h = hashlib.sha256()
    _progress.update(phase="download", done=0, total=info.get("size") or 0)
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 18):
            h.update(chunk)
            f.write(chunk)
            _progress["done"] += len(chunk)
    _progress["phase"] = "verify"
    if h.hexdigest() != info["sha256"]:
        dest.unlink(missing_ok=True)
        raise ValueError("Le fichier téléchargé ne correspond pas à l'empreinte annoncée : installation annulée")


def install() -> str:
    """Télécharge, vérifie puis lance l'installateur en silence (il ferme Hover et le relance). Renvoie la version installée."""
    if current_version() is None:
        raise RuntimeError("Hover tourne depuis le dossier du projet : rien à mettre à jour ici")
    state = check(force=True)
    if not state["available"] or not _cache["info"]:
        raise RuntimeError("Hover est déjà à jour")
    info = _cache["info"]
    _progress.update(phase="download", done=0, total=info.get("size") or 0, version=info["version"], error=None)
    folder = Path(tempfile.mkdtemp(prefix="hover-maj-"))
    exe = folder / ASSET
    download(info, exe)
    _progress["phase"] = "install"
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    args = [str(exe), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    try:
        subprocess.Popen(args, creationflags=flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0), close_fds=True)
    except OSError:   # Windows refuse de sortir du « job » du parent : on lance sans
        subprocess.Popen(args, creationflags=flags, close_fds=True)
    return info["version"]


def install_in_background() -> None:
    """Lance l'installation sans bloquer : l'avancement se lit dans check()['progress']."""
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("Une mise à jour est déjà en cours")

    def run():
        try:
            install()
        except Exception as e:
            _progress.update(phase="error", error=str(e) if isinstance(e, (RuntimeError, ValueError)) else "Téléchargement impossible : réessaie dans un moment")
        finally:
            _run_lock.release()
    threading.Thread(target=run, daemon=True).start()


def night_due(now: time.struct_time) -> bool:
    return 3 <= now.tm_hour < 5
