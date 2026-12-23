"""Catalogue des applications installées sur CE PC (lu à la demande, rien n'est codé en dur : il suit le PC où tourne le serveur),
lancement d'une application du catalogue, favoris, et logo de chaque application ou fenêtre."""
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

from . import icons

FAVORITES_FILE = Path(__file__).resolve().parent.parent / ".favorites.json"   # ignoré par Git ; noms, pas chemins : suit un changement de PC
CACHE_SECONDS = 120

# entrées du menu Démarrer qui ne sont pas des applications
_NOISE = re.compile(r"d[ée]sinstall|uninstall|\baide\b|\bhelp\b|documentation|lisez[- ]moi|read ?me|site web|website|"
                    r"notes? de (la )?version|release notes|^manuel|user guide|guide de l'utilisateur", re.I)

_state = {"at": 0.0, "apps": []}
_icon_sources: dict[str, str] = {}   # clé de logo -> élément du shell : seul ce registre permet de lire un logo (jamais un chemin libre)


def app_id(raw_app_id: str) -> str:
    return hashlib.sha1(raw_app_id.encode("utf-8")).hexdigest()[:12]


def register_icon(source: str) -> str:
    key = icons.icon_key(source)
    _icon_sources[key] = source
    return key


def icon_source(key: str) -> str | None:
    return _icon_sources.get(key)


def _read_start_apps() -> list[dict]:
    cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                         capture_output=True, text=True, encoding="utf-8", timeout=30,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    return parse_start_apps(out)


HOVER_ICON = str(Path(__file__).resolve().parent.parent / "static" / "hover.ico")


def parse_start_apps(out: str) -> list[dict]:
    if not out.strip():
        return []
    data = json.loads(out)
    return data if isinstance(data, list) else [data]   # une seule application : PowerShell renvoie un objet, pas une liste


def build_catalog(raw: list[dict]) -> list[dict]:
    """Nettoie la liste brute : sans doublons de nom, sans entrées parasites, triée par nom."""
    seen, apps = set(), []
    for item in raw:
        name, raw_id = str(item.get("Name") or "").strip(), str(item.get("AppID") or "").strip()
        if not name or not raw_id or _NOISE.search(name) or name.lower() in seen:
            continue
        seen.add(name.lower())
        # pour Hover, le logo est lu dans notre fichier : Windows peut en montrer un autre, gardé en mémoire
        source = HOVER_ICON if raw_id == "Hover.PC" else "shell:AppsFolder\\" + raw_id
        apps.append({"id": app_id(raw_id), "name": name, "raw_id": raw_id, "store": "!" in raw_id,
                     "icon": register_icon(source)})
    apps.sort(key=lambda a: a["name"].casefold())
    return apps


def apps(force: bool = False) -> list[dict]:
    if force or not _state["apps"] or time.time() - _state["at"] > CACHE_SECONDS:
        _state["apps"], _state["at"] = build_catalog(_read_start_apps()), time.time()
    return _state["apps"]


def find(app_id_: str) -> dict | None:
    return next((a for a in apps() if a["id"] == app_id_), None)


def launch(app_id_: str) -> str:
    """Lance une application DU CATALOGUE (jamais une commande libre). Renvoie son nom."""
    found = find(app_id_)
    if found is None:
        raise KeyError(app_id_)
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + found["raw_id"]],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return found["name"]


# ---- Favoris (par nom : ils survivent à un changement de PC) ----
def load_favorites(path: Path = FAVORITES_FILE) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [str(n) for n in data] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def set_favorite(name: str, on: bool, path: Path = FAVORITES_FILE) -> list[str]:
    favs = [n for n in load_favorites(path) if n.casefold() != name.casefold()]
    if on:
        favs.append(name)
    path.write_text(json.dumps(favs, ensure_ascii=False), encoding="utf-8")
    return favs


# ---- Lien entre fenêtres ouvertes et applications ----
def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def _exe_stem(raw_id: str) -> str:
    """Nom du programme d'une application classique (« C:\\...\\code.exe » ou « {GUID}\\...\\code.exe » -> « code »)."""
    if raw_id.lower().endswith(".exe"):
        return re.split(r"[\\/]", raw_id)[-1][:-4].casefold()
    return ""


def match_app(win: dict, catalog: list[dict]) -> dict | None:
    """Application du catalogue à laquelle appartient une fenêtre ouverte (None si on ne sait pas)."""
    aumid, process = (win.get("aumid") or "").casefold(), (win.get("process") or "").casefold()
    title = _norm(win.get("title"))
    for a in catalog:   # 1. identifiant d'application déclaré par la fenêtre (le plus fiable)
        if aumid and a["raw_id"].casefold() == aumid:
            return a
    if process and process != "applicationframehost":
        for a in catalog:   # 2. même programme
            if _exe_stem(a["raw_id"]) == process:
                return a
        for a in catalog:   # 3. même nom que le programme
            if _norm(a["name"]) == _norm(process):
                return a
        if len(_norm(process)) >= 4:
            for a in catalog:   # 4. le nom du programme est un mot de celui de l'application (« opera » dans « Navigateur Opera GX », « code » dans « Visual Studio Code », mais pas dans « OpenCode »)
                if _norm(process) in re.split(r"[^a-z0-9]+", a["name"].casefold()):
                    return a
    else:
        for a in catalog:   # 5. fenêtre du Store hébergée par Windows : on la reconnaît à son titre
            if a["store"] and len(_norm(a["name"])) >= 4 and _norm(a["name"]) in title:
                return a
    return None


def window_icon_key(win: dict, catalog: list[dict]) -> str | None:
    """Clé du logo d'une fenêtre : celui de son application du catalogue, sinon l'icône de son programme."""
    found = match_app(win, catalog)
    if found:
        return found["icon"]
    return register_icon(win["exe"]) if win.get("exe") and (win.get("process") or "").casefold() != "applicationframehost" else None


def running_names(windows: list[dict], catalog: list[dict]) -> set[str]:
    """Noms des applications du catalogue qui ont au moins une fenêtre ouverte."""
    return {a["name"] for w in windows if (a := match_app(w, catalog))}
