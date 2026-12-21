"""Mise à jour : seule une publication complète, au bon nom et à l'empreinte cohérente peut être installée."""
import hashlib

import pytest

from app import updater

H = "a" * 64
URL = updater.DOWNLOAD_PREFIX + "v1.14.0/Hover-Setup.exe"


def release(**kw):
    r = {"tag_name": "v1.14.0", "body": f"## Hover\n\nSHA-256 de Hover-Setup.exe : {H}", "draft": False, "prerelease": False,
         "assets": [{"name": "Hover-Setup.exe", "browser_download_url": URL, "size": 5, "digest": "sha256:" + H}]}
    r.update(kw)
    return r


def test_publication_valide():
    info = updater.pick_release(release())
    assert info["version"] == "1.14.0" and info["sha256"] == H and info["url"] == URL


@pytest.mark.parametrize("changes", [
    {"draft": True}, {"prerelease": True}, {"tag_name": "nightly"},
    {"assets": []},
    {"assets": [{"name": "autre.exe", "browser_download_url": URL, "digest": "sha256:" + H}]},
    {"assets": [{"name": "Hover-Setup.exe", "browser_download_url": "https://exemple.org/Hover-Setup.exe", "digest": "sha256:" + H}]},
    {"assets": [{"name": "Hover-Setup.exe", "browser_download_url": URL, "digest": "sha256:" + "b" * 64}]},   # empreintes contradictoires
    {"assets": [{"name": "Hover-Setup.exe", "browser_download_url": URL}], "body": "rien"},   # aucune empreinte
])
def test_publication_refusee(changes):
    assert updater.pick_release(release(**changes)) is None


def test_empreinte_depuis_les_notes_seules():
    r = release()
    del r["assets"][0]["digest"]
    assert updater.pick_release(r)["sha256"] == H


def test_comparaison_des_versions():
    assert updater.parse_version("1.10.0") > updater.parse_version("1.9.9")
    assert updater.parse_version("v1.2") is None and updater.parse_version("1.2.3-beta") is None


def test_telechargement_corrompu_refuse(tmp_path, monkeypatch):
    class R:
        def __init__(self, data): self.data = data
        def read(self, n): d, self.data = self.data, b""; return d
        def __enter__(self): return self
        def __exit__(self, *a): pass
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: R(b"pas le bon fichier"))
    dest = tmp_path / "x.exe"
    with pytest.raises(ValueError):
        updater.download({"url": URL, "sha256": H}, dest)
    assert not dest.exists()
    good = b"bon"
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: R(good))
    updater.download({"url": URL, "sha256": hashlib.sha256(good).hexdigest()}, dest)
    assert dest.read_bytes() == good


def test_rien_a_installer_depuis_le_dossier_du_projet(monkeypatch):
    monkeypatch.setattr(updater, "current_version", lambda: None)
    with pytest.raises(RuntimeError):
        updater.install()


def test_verification_et_installation(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "current_version", lambda: "1.13.2")
    monkeypatch.setattr(updater, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(updater, "_fetch_latest", lambda: updater.pick_release(release()))
    st = updater.check(force=True)
    assert st["available"] and st["latest"] == "1.14.0" and not st["auto"]
    lance = []
    monkeypatch.setattr(updater, "download", lambda info, dest: dest.write_bytes(b"x"))
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: lance.append(args))
    assert updater.install() == "1.14.0" and lance[0][1:] == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    monkeypatch.setattr(updater, "current_version", lambda: "1.14.0")
    assert not updater.check(force=True)["available"]


def test_option_de_nuit(monkeypatch, tmp_path):
    import time
    monkeypatch.setattr(updater, "STATE", tmp_path / "s.json")
    updater.save_state(auto=True)
    assert updater.load_state()["auto"] is True
    assert updater.night_due(time.struct_time((2026, 1, 1, 4, 0, 0, 0, 1, 0))) and not updater.night_due(time.struct_time((2026, 1, 1, 14, 0, 0, 0, 1, 0)))


def test_avancement_du_telechargement(monkeypatch, tmp_path):
    donnees = b"x" * 700000

    class R:
        def __init__(self): self.d = donnees
        def read(self, n): d, self.d = self.d[:n], self.d[n:]; return d
        def __enter__(self): return self
        def __exit__(self, *a): pass
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: R())
    updater.download({"url": URL, "sha256": hashlib.sha256(donnees).hexdigest(), "size": len(donnees)}, tmp_path / "x.exe")
    assert updater._progress["done"] == len(donnees) and updater._progress["total"] == len(donnees) and updater._progress["phase"] == "verify"


def test_installation_en_arriere_plan_signale_l_erreur(monkeypatch):
    import time
    monkeypatch.setattr(updater, "install", lambda: (_ for _ in ()).throw(RuntimeError("Hover est déjà à jour")))
    updater.install_in_background()
    for _ in range(50):
        if updater._progress["phase"] == "error":
            break
        time.sleep(0.02)
    assert updater._progress["phase"] == "error" and "déjà à jour" in updater._progress["error"]
    assert updater._run_lock.acquire(blocking=False)   # le verrou est bien rendu
    updater._run_lock.release()
