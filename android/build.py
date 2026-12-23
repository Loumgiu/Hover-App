"""Compile l'APK Hover sans Gradle : aapt2 -> javac -> d8 -> zipalign -> apksigner.
Usage : python android/build.py [code_version]     Résultat : android/build/Hover.apk
Outils attendus dans le dossier Android de l'utilisateur (JDK 17 + SDK Android 34), ou variables HOVER_JDK / HOVER_SDK."""
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
JDK = Path(os.environ.get("HOVER_JDK", Path.home() / "Android" / "jdk17" / "jdk-17.0.21.1+2"))
SDK = Path(os.environ.get("HOVER_SDK", Path.home() / "Android" / "sdk"))
BT = SDK / "build-tools" / "34.0.0"
JAR = SDK / "platforms" / "android-34" / "android.jar"
OUT = HERE / "build"
KEYSTORE = HERE / "hover.keystore"   # clé de signature locale (ignorée par Git) : à GARDER, sinon une mise à jour ne s'installera plus par-dessus
PASS = os.environ.get("HOVER_KEY_PASS", "hoverapp")
VERSION_CODE = sys.argv[1] if len(sys.argv) > 1 else "1"


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "JAVA_HOME": str(JDK)})
    if r.returncode:
        sys.exit(f"ÉCHEC : {' '.join(map(str, cmd[:2]))}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "classes").mkdir(parents=True)
    (OUT / "dex").mkdir()
    run(BT / "aapt2.exe", "compile", "--dir", HERE / "res", "-o", OUT / "res.zip")
    shutil.copytree(HERE / "assets", OUT / "assets")   # « Mes PC » et ses animations, avec les polices de l'interface
    for f in (HERE.parent / "static" / "fonts").glob("*.woff2"):
        shutil.copy2(f, OUT / "assets")
    run(BT / "aapt2.exe", "link", "-A", OUT / "assets", "-o", OUT / "base.apk", "-I", JAR, "--manifest", HERE / "AndroidManifest.xml",
        "--min-sdk-version", "30", "--target-sdk-version", "34", "--version-code", VERSION_CODE, "--version-name", f"1.{VERSION_CODE}", OUT / "res.zip")
    sources = [str(p) for p in (HERE / "src").rglob("*.java")]
    run(JDK / "bin" / "javac.exe", "-encoding", "UTF-8", "-source", "8", "-target", "8", "-Xlint:-options", "-classpath", JAR, "-d", OUT / "classes", *sources)
    classes = [str(p) for p in (OUT / "classes").rglob("*.class")]
    run(BT / "d8.bat", "--lib", JAR, "--min-api", "30", "--output", OUT / "dex", *classes)
    with zipfile.ZipFile(OUT / "base.apk") as src, zipfile.ZipFile(OUT / "unaligned.apk", "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.write(OUT / "dex" / "classes.dex", "classes.dex")
    run(BT / "zipalign.exe", "-p", "-f", "4", OUT / "unaligned.apk", OUT / "aligned.apk")
    if not KEYSTORE.exists():
        run(JDK / "bin" / "keytool.exe", "-genkeypair", "-keystore", KEYSTORE, "-alias", "hover", "-keyalg", "RSA", "-keysize", "2048",
            "-validity", "36500", "-storepass", PASS, "-keypass", PASS, "-dname", "CN=Hover")
    run(BT / "apksigner.bat", "sign", "--ks", KEYSTORE, "--ks-pass", f"pass:{PASS}", "--key-pass", f"pass:{PASS}",
        "--out", OUT / "Hover.apk", OUT / "aligned.apk")
    print(run(BT / "apksigner.bat", "verify", "--verbose", OUT / "Hover.apk").strip().splitlines()[0])
    print(f"OK : {OUT / 'Hover.apk'} ({(OUT / 'Hover.apk').stat().st_size // 1024} Ko)")


main()
