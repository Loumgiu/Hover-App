"""Suivi permanent : causes des gels, séances, fichier, accès réservé au PC."""
import json

from fastapi.testclient import TestClient

from app import suivi
from app.main import app
from app.telemetry import Telemetry


def rejouer(images):
    """images : (capture, réception, affichage, attente cumulée, blocage cumulé[, caché])."""
    t = Telemetry()
    for n, (cap, rx, show, wait, stall, *cache) in enumerate(images, 1):
        t.waited, t.stalled = wait, stall
        t.frame_sent(n, cap, cap + 1, cap + 1, 100)
        t.frames_shown([[n, rx, rx + 1, show, *cache]])
    return [c for _, c in t.take_freezes()]


def test_cause_de_chaque_gel():
    base = (1000, 1010, 1020, 0, 0)
    assert rejouer([base, (1016, 1026, 1036, 0, 0)]) == []                              # fluide
    assert rejouer([base, (1016, 1500, 1510, 0, 0)]) == ["réseau"]                      # partie à l'heure, arrivée tard
    assert rejouer([base, (1500, 1510, 1520, 450, 0)]) == ["réseau"]                    # le PC attendait le téléphone
    assert rejouer([base, (1500, 1510, 1520, 0, 400)]) == ["pc"]                        # encodeur ou capture bloqués
    assert rejouer([base, (1016, 1026, 1500, 0, 0)]) == ["téléphone"]                   # arrivée à l'heure, affichée tard
    assert rejouer([base, (6000, 6010, 6020, 0, 0)]) == []                              # rien n'a bougé à l'écran : pas un gel
    assert rejouer([base, (1000, 1500, 1510, 0, 0)]) == []                              # version nette de la même image
    assert rejouer([base, (1016, 1026, 9000, 0, 0, 1)]) == []                           # écran du téléphone éteint


def test_seance_reprise_apres_coupure_et_relecture(tmp_path):
    j = suivi.Suivi(tmp_path / "s.json")
    s = j.open(5, "opera")
    j.tick(s, {"fps": 60, "total": 40, "kbps": 2000, "rtt": 20, "level": 0}, "direct", True, {"net": "cellular", "trous": 2})
    j.event(s, 300, "réseau")
    s2 = j.open(5, "opera", 2500)                    # le téléphone revient avant que l'ancienne liaison soit fermée
    assert s2 is s and len(j.sessions) == 1
    j.close(s, 0)
    assert s["ouverte"]                              # l'ancienne liaison ne ferme pas la séance reprise
    j.close(s, 1)
    assert not s["ouverte"] and s["nb"] == {"réseau": 1, "coupure": 1} and s["fige_ms"] == 2800
    j.write(j.dump())
    v = suivi.Suivi(tmp_path / "s.json").view()[0]
    assert v["niveau"] == "mauvais" and "coupures de connexion" in v["phrase"] and v["reseau"] == "4G/5G" and 3 in v["bandes"] and "hwnd" not in v
    assert "image figée 300 ms (réseau)" in j.text()
    assert j.open(5, "opera") is not s and j.open(6, "code", 900)["app"] == "code" and len(j.sessions) == 3


def test_fichier_abime_et_limites(tmp_path):
    f = tmp_path / "s.json"
    f.write_text("{abc", encoding="utf-8")
    j = suivi.Suivi(f)
    for i in range(60):
        j.open(i, "x")
    for _ in range(500):
        j.event(j.sessions[-1], 250, "réseau")
    assert len(j.sessions) == suivi.KEEP and len(j.sessions[-1]["gels"]) == suivi.MAX_EVENTS and j.sessions[-1]["nb"]["réseau"] == 500
    j.sessions[-1]["fin"] += 10
    assert suivi.verdict(j.sessions[-1])["gels_nb"] == 500 and suivi.strip(j.sessions[-1]) == []


def test_reserve_au_pc(suivi_isole):
    pc = TestClient(app, client=("127.0.0.1", 1), base_url="http://127.0.0.1:8000", headers={"x-hover-pc": "1"})
    tel = TestClient(app, client=("192.168.1.9", 1), base_url="http://127.0.0.1:8000", headers={"x-hover-pc": "1"})
    s = suivi_isole.open(1, "opera")
    suivi_isole.close(s, 0)
    assert tel.get("/pc/suivi").status_code == 403 and tel.delete("/pc/suivi").status_code == 403
    assert len(pc.get("/pc/suivi").json()["seances"]) == 1
    assert "Suivi des dernières séances" in pc.get("/pc/diagnostic").json()["text"]
    assert pc.delete("/pc/suivi").status_code == 200 and pc.get("/pc/suivi").json()["seances"] == []
    assert json.loads(suivi_isole.path.read_text(encoding="utf-8")) == []


def test_pertes_et_silences_du_reseau_sont_gardes(tmp_path):
    from app.suivi import Suivi
    j = Suivi(tmp_path / "s.json"); s = j.open(1, "opera")
    j.losses(s, 200, 3, 2, [(300, 5), (220, 0)]); j.losses(s, 100, 0, 0, [])
    assert s["paquets"] == {"recus": 300, "perdus": 3, "repares": 2, "coupures": 1, "retards": 1}
    assert [x[1:] for x in s["silences"]] == [[300, 5], [220, 0]]
    assert "silences" not in j.view()[0]


def test_sens_bloque_pendant_un_gel(tmp_path):
    j = suivi.Suivi(tmp_path / "s.json"); s = j.open(1, "opera")
    assert suivi.blocked_way(s, 100.0, 900) == ""                      # téléphone sans battements : on n'affirme rien
    j.ways(s, [(99.8, 850, 0)], "haut")
    assert "réponses" in suivi.blocked_way(s, 100.0, 900) and "aucun" in suivi.blocked_way(s, 200.0, 900)
    j.ways(s, [(99.7, 900, 3)], "bas")
    assert "deux sens" in suivi.blocked_way(s, 100.0, 900)
    assert "sens" not in j.view()[0]


def test_battements_du_telephone(monkeypatch):
    from app import rtc
    t = [1000.0]; monkeypatch.setattr(rtc.time, "time", lambda: t[0])
    lien = rtc.RtcLink()
    for n, pas, z in ((1, 0, False), (2, .1, False), (5, .8, False), (4, .01, False), (6, 5, True), (7, .1, False)):
        t[0] += pas; lien.heard(n, z)
    assert [x[1:] for x in lien.take_gaps()] == [(800, 2)] and lien.take_gaps() == []   # la veille du téléphone n'est pas un blocage


def test_vie_de_la_liaison_rapide(tmp_path):
    j = suivi.Suivi(tmp_path / "s.json"); s = j.open(1, "opera")
    j.link(s, "ouverte")
    assert "liaison rapide" not in j.text()                # ouverte et jamais perdue : rien à signaler
    j.link(s, "canal fermé"); j.link(s, "ouverte")
    assert "canal fermé" in j.text() and "liaison" not in j.view()[0]
    for _ in range(100):
        j.link(s, "x")
    assert len(s["liaison"]) == 40


def test_gel_pendant_une_grosse_image(tmp_path):
    j = suivi.Suivi(tmp_path / "s.json"); s = j.open(1, "opera")
    j.big(s, []); assert "grosses" not in s
    j.event(s, 500, "réseau")
    t = s["gels"][0][0]
    j.big(s, [(t - 30, "nette", 90, 800), (t + 0.4, "nette", 174, 510)])
    assert "image nette de 174 Ko en route pendant 510 ms" in j.text() and "90 Ko" not in j.text() and "grosses" not in j.view()[0]
