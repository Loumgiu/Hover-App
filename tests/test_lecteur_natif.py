"""Lecteur natif : la page et l'application Android doivent parler la même langue (aucun téléphone ici pour le vérifier autrement)."""
import re
from pathlib import Path

from app import suivi

ROOT = Path(__file__).parent.parent
PAGE = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JAVA = "".join(f.read_text(encoding="utf-8") for f in (ROOT / "android" / "src").rglob("*.java"))
NAT = PAGE[PAGE.index("const Nat = "):PAGE.index("const Video = ")]


def test_chaque_appel_de_la_page_existe_dans_l_application():
    pont = JAVA[JAVA.index("private class Bridge"):]
    fonctions = {n: len([a for a in args.split(",") if a.strip()]) for n, args in re.findall(r"@JavascriptInterface\s+public \w+ (\w+)\(([^)]*)\)", pont)}
    appels = set(re.findall(r"\bA\.(video\w+)", NAT))
    assert appels and appels <= set(fonctions)
    assert {k: v for k, v in fonctions.items() if k.startswith("video")} == {
        "videoOpen": 3, "videoFeed": 4, "videoPending": 1, "videoShown": 1, "videoWatch": 1, "videoName": 1, "videoClose": 1, "videoPlace": 4, "videoHide": 0, "videoNow": 0}


def test_chaque_message_de_l_application_existe_dans_la_page():
    messages = set(re.findall(r'tell\("Nat\.(\w+)\(', JAVA))
    assert messages == {"lost", "fail", "shown"} and all(re.search(rf"^    {m}\(", NAT, re.M) for m in messages)


def test_le_suivi_dit_quel_lecteur(tmp_path):
    j = suivi.Suivi(tmp_path / "s.json"); s = j.open(1, "opera")
    assert "lecteur" not in j.text()
    s["lecteur"] = "natif c2.qti"
    assert "lecteur natif c2.qti" in j.text()
