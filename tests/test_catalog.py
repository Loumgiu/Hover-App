import io
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import catalog, icons
from app.main import app

RAW = [
    {"Name": "Bloc-notes", "AppID": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"},
    {"Name": "Visual Studio Code", "AppID": "C:\\Utilisateurs\\x\\AppData\\Local\\Programs\\Microsoft VS Code\\Code.exe"},
    {"Name": "Désinstaller Truc", "AppID": "C:\\Truc\\unins000.exe"},          # parasite
    {"Name": "Aide de Truc", "AppID": "C:\\Truc\\aide.exe"},                    # parasite
    {"Name": "bloc-notes", "AppID": "autre.doublon"},                           # doublon de nom
    {"Name": "Navigateur Opera GX", "AppID": "OperaSoftware.OperaGXWebBrowser.1795173525"},
    {"Name": "Discord", "AppID": "com.squirrel.Discord.Discord"},
    {"Name": "", "AppID": "vide"},                                              # sans nom
]


def test_catalogue_nettoye_trie_sans_doublons():
    apps = catalog.build_catalog(RAW)
    assert [a["name"] for a in apps] == ["Bloc-notes", "Discord", "Navigateur Opera GX", "Visual Studio Code"]
    assert apps[0]["store"] is True and apps[3]["store"] is False
    assert len({a["id"] for a in apps}) == len(apps)                           # identifiants distincts
    assert apps == catalog.build_catalog(RAW)                                  # et stables d'un appel à l'autre


def test_une_seule_application_ou_sortie_vide():
    assert catalog.parse_start_apps("") == []
    assert catalog.parse_start_apps(json.dumps({"Name": "Seule", "AppID": "x"})) == [{"Name": "Seule", "AppID": "x"}]
    assert len(catalog.parse_start_apps(json.dumps(RAW))) == len(RAW)


def test_favoris_par_nom_sans_casse(tmp_path):
    f = tmp_path / "fav.json"
    assert catalog.load_favorites(f) == []
    catalog.set_favorite("Discord", True, f)
    catalog.set_favorite("Calculatrice", True, f)
    assert catalog.set_favorite("discord", False, f) == ["Calculatrice"]       # retrait insensible à la casse
    f.write_text("pas du json", encoding="utf-8")
    assert catalog.load_favorites(f) == []                                     # fichier abîmé : pas d'erreur


def test_lancement_seulement_pour_une_application_du_catalogue(monkeypatch):
    apps = catalog.build_catalog(RAW)
    monkeypatch.setattr(catalog, "apps", lambda force=False: apps)
    lances = []
    monkeypatch.setattr(catalog.subprocess, "Popen", lambda cmd, **kw: lances.append(cmd))
    with pytest.raises(KeyError):
        catalog.launch("cmd /c calc")                                          # jamais une commande libre
    assert lances == []
    assert catalog.launch(apps[0]["id"]) == "Bloc-notes"
    assert lances == [["explorer.exe", "shell:AppsFolder\\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"]]


def test_correspondance_fenetre_application():
    apps = catalog.build_catalog(RAW)
    nom = lambda w: (catalog.match_app(w, apps) or {}).get("name")
    assert nom({"aumid": "microsoft.windowsnotepad_8wekyb3d8bbwe!app", "process": "notepad"}) == "Bloc-notes"   # identifiant déclaré
    assert nom({"process": "Code"}) == "Visual Studio Code"                    # même programme
    assert nom({"process": "discord"}) == "Discord"                            # même nom
    assert nom({"process": "opera"}) == "Navigateur Opera GX"                  # nom partiel
    assert nom({"process": "ApplicationFrameHost", "title": "Bloc-notes"}) == "Bloc-notes"   # fenêtre du Store hébergée
    assert nom({"process": "inconnu", "title": "x"}) is None
    opencode = {"id": "x", "name": "OpenCode", "raw_id": "ai.opencode.desktop", "store": False, "icon": "x"}
    apps = [opencode] + apps                                                   # « code » n'est pas un mot de « OpenCode » : pas de confusion avec VS Code
    assert (catalog.match_app({"process": "Code"}, apps) or {}).get("name") == "Visual Studio Code"
    assert catalog.running_names([{"process": "discord"}, {"process": "inconnu"}], apps) == {"Discord"}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows seulement")
def test_logo_officiel_d_un_programme_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(icons, "CACHE_DIR", tmp_path / "cache")
    exe = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "cmd.exe")
    data = icons.get_icon(exe)
    img = Image.open(io.BytesIO(data))
    assert img.format == "PNG" and img.size == (icons.SIZE_PX, icons.SIZE_PX) and img.mode == "RGBA"
    assert img.getchannel("A").getextrema()[1] == 255                          # il y a bien une image visible
    assert list((tmp_path / "cache").glob("*.png"))                            # mise en cache
    assert icons.get_icon(exe) == data                                         # relue depuis le cache
    assert icons.get_icon("C:\\chemin\\qui\\n\\existe\\pas.exe") is None


def test_api_apps_logos_et_acces(monkeypatch):
    apps = catalog.build_catalog(RAW)
    monkeypatch.setattr(catalog, "apps", lambda force=False: apps)
    monkeypatch.setattr(catalog, "load_favorites", lambda path=None: ["Discord"])
    monkeypatch.setattr("app.main.winapi.list_windows", lambda: [{"hwnd": 1, "title": "Discord", "process": "discord", "exe": "", "aumid": ""}])
    c, h = TestClient(app), {"x-token": app.state.token}
    assert c.get("/api/apps").status_code == 401                               # jeton obligatoire
    liste = c.get("/api/apps", headers=h).json()
    discord = next(a for a in liste if a["name"] == "Discord")
    assert discord["running"] and discord["favorite"]
    assert not next(a for a in liste if a["name"] == "Bloc-notes")["running"]
    assert "raw_id" not in discord                                             # pas d'identifiants internes vers le téléphone
    assert c.post("/api/apps/zzz/launch", headers=h).status_code == 404
    assert c.get("/api/icons/0123456789abcdef.png", headers=h).status_code == 404   # clé inconnue : jamais un chemin libre
    assert c.get(f"/api/icons/{discord['icon']}.png").status_code == 401
