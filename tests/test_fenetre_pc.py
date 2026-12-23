"""La fenêtre Hover du PC : la sienne quand c'est possible, sinon celle d'Edge."""
import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.fixture
def pc(monkeypatch):
    loader = importlib.machinery.SourceFileLoader("hover_pc", str(ROOT / "hover_pc.pyw"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("hover_pc", loader))
    monkeypatch.setattr("sys.argv", ["hover_pc.pyw", "8016"])
    loader.exec_module(module)   # importer n'ouvre rien
    monkeypatch.setattr(module, "up", lambda: True)
    monkeypatch.setattr(module, "show_existing", lambda: False)
    return module


@pytest.mark.parametrize("moteur,fenetre", [("edgechromium", True), ("mshtml", False)])
def test_fenetre_a_nous_ou_secours(pc, monkeypatch, moteur, fenetre):
    import webview
    from webview.platforms import winforms
    vu = []
    monkeypatch.setattr(winforms, "renderer", moteur)
    monkeypatch.setattr(webview, "create_window", lambda *a, **k: vu.append(a))
    monkeypatch.setattr(webview, "start", lambda **k: vu.append(Path(k["icon"]).exists()))
    monkeypatch.setattr(pc, "open_browser", lambda: vu.append("edge"))
    pc.main()
    assert vu == ([("Hover", "http://127.0.0.1:8016/pc"), True] if fenetre else ["edge"])


def test_une_seule_fenetre(pc, monkeypatch):
    monkeypatch.setattr(pc, "show_existing", lambda: True)
    monkeypatch.setattr(pc, "open_window", lambda: pytest.fail("seconde fenêtre"))
    pc.main()


def test_le_raccourci_et_la_fenetre_ont_le_meme_nom_de_tache():
    assert (ROOT / "installer/hover.iss").read_text("utf-8").count('AppUserModelID: "Hover.PC"') == 2
    assert '"Hover.PC"' in (ROOT / "hover_pc.pyw").read_text("utf-8")


def test_la_liste_du_telephone_montre_hover_et_non_python():
    from app import catalog, winapi
    forms = lambda: "WindowsForms10.Window.8.app.0.x"
    assert winapi.is_hover_window("pythonw", "Hover", forms)
    assert not winapi.is_hover_window("pythonw", "Mon script", forms) and not winapi.is_hover_window("explorer", "Hover", forms)
    assert not winapi.is_hover_window("pythonw", "Hover", lambda: "TkTopLevel")
    fenetre = {"process": "Hover", "title": "Hover", "aumid": "Hover.PC", "exe": winapi.HOVER_ICON}
    raccourci = [{"name": "Hover", "raw_id": "Hover.PC", "store": False, "icon": "logo"}]
    assert catalog.window_icon_key(fenetre, raccourci) == "logo" and catalog.window_icon_key(fenetre, [])   # sans raccourci : le fichier du logo
    assert Path(winapi.HOVER_ICON).exists()


def test_le_logo_de_hover_vient_de_son_fichier():
    from app import catalog, icons
    hover, autre = catalog.build_catalog([{"Name": "Hover", "AppID": "Hover.PC"}, {"Name": "Zed", "AppID": "zed"}])
    assert hover["icon"] == icons.icon_key(catalog.HOVER_ICON) and catalog.icon_source(hover["icon"]) == catalog.HOVER_ICON
    assert autre["icon"] != hover["icon"]
