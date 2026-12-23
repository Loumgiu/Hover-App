"""Fabrique installer/dist/Hover-Setup.exe : Hover, Python et l'APK dans un seul fichier.
Prérequis : Inno Setup 6 (winget install JRSoftware.InnoSetup) et android/build/Hover.apk (python android/build.py N).
Usage : python installer/build.py 1.0.0 [--essai]   (--essai : autre nom et port 8016, pour tester à côté du vrai Hover)"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK, DIST = ROOT / "installer" / "work", ROOT / "installer" / "dist"
PY_URL = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
PY_SHA = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
SKIP = {"playwright", "pytest", "httpx"}   # navigateur intégré (retiré de l'interface) et tests
FILES = ["run.py", "hover_pc.pyw", "hover_tray.pyw", "secours.pyw", "activer-reveil.ps1", "activer-deverrouillage.ps1", "LICENSE", "LICENCES-TIERCES.md"]


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--essai"]
    if len(args) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", args[0]):
        sys.exit(__doc__)
    if sys.version_info[:2] != (3, 11):
        sys.exit("À lancer avec Python 3.11, la version embarquée.")
    apk = ROOT / "android" / "build" / "Hover.apk"
    iscc = next((p for v in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles")
                 for p in [Path(os.environ.get(v, "")) / ("Programs" if v == "LOCALAPPDATA" else "") / "Inno Setup 6" / "ISCC.exe"] if p.exists()), None)
    if not apk.exists() or not iscc:
        sys.exit("Il manque " + ("l'APK (python android/build.py N)" if not apk.exists() else "Inno Setup 6"))

    WORK.mkdir(parents=True, exist_ok=True)
    archive = WORK / "python-embed.zip"
    if not archive.exists():
        urllib.request.urlretrieve(PY_URL, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PY_SHA:
        archive.unlink()
        sys.exit("Archive Python inattendue : effacée, relance.")

    out = WORK / "hover"
    if out.exists():
        shutil.rmtree(out)
    py = out / "python"
    with zipfile.ZipFile(archive) as z:
        z.extractall(py)
    (py / "python311._pth").write_text("python311.zip\n.\n..\nimport site\n", encoding="ascii")   # « .. » : dossier de Hover
    wanted = [r for r in (ROOT / "requirements.txt").read_text(encoding="utf-8").split() if re.split(r"[\[><=]", r)[0] not in SKIP]
    frozen = WORK / "versions.txt"   # exactement les versions testées ici
    frozen.write_text(subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True), encoding="utf-8")
    site = py / "Lib" / "site-packages"
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary=:all:", "--no-binary=proxy_tools", "--no-compile",   # proxy_tools : publié en sources seulement
                           "--target", str(site), "-c", str(frozen), *wanted])
    shutil.rmtree(site / "bin", ignore_errors=True)
    for name in FILES:
        shutil.copy2(ROOT / name, out / name)
    for name in ("app", "static"):
        shutil.copytree(ROOT / name, out / name, ignore=shutil.ignore_patterns("__pycache__"))
    (out / "VERSION").write_text(args[0], encoding="utf-8")   # lu par le diagnostic
    (out / "android" / "build").mkdir(parents=True)
    shutil.copy2(apk, out / "android" / "build" / "Hover.apk")
    # compilé d'avance (démarrage rapide), sans inscrire le chemin de ce PC dans les fichiers
    subprocess.check_call([sys.executable, "-m", "compileall", "-q", "-s", str(out), "-p", "Hover", str(site), str(out / "app")])
    me = os.environ.get("USERNAME", "").encode()
    traces = [p for p in out.rglob("*") if p.is_file() and me and re.search(rb"Users[\\/]+" + re.escape(me), p.read_bytes(), re.I)]
    if traces:
        sys.exit(f"Chemins personnels dans le paquet : {traces[:5]}")
    secrets = [p for p in out.rglob("*") if p.name in (".token", ".pin", ".devices.json", ".windows.json", ".rotation.json", ".suivi.json", ".tls.pem") or p.suffix == ".keystore"]
    if secrets:
        sys.exit(f"Fichiers privés dans le paquet : {secrets}")

    DIST.mkdir(exist_ok=True)   # images : installer/art/render.py
    subprocess.check_call([str(iscc), "/Qp", f"/DVersion={args[0]}", *(["/DEssai"] if "--essai" in sys.argv else []), str(ROOT / "installer" / "hover.iss")])
    exe = DIST / ("Hover-Essai.exe" if "--essai" in sys.argv else "Hover-Setup.exe")
    print(f"OK : {exe} ({exe.stat().st_size / 1e6:.0f} Mo)")


if __name__ == "__main__":
    main()
