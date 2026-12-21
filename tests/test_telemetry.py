import time
from datetime import datetime, timezone

from app import tailnet, telemetry
from app.telemetry import Clock, Telemetry


def test_horloge_garde_l_echange_le_plus_rapide():
    c = Clock()
    c.update(1000, 80)
    c.update(1010, 40)     # plus rapide : retenu
    c.update(5000, 400)    # lent : ignoré
    assert (c.offset, c.rtt) == (1010, 40)


def test_latence_par_etage():
    t = Telemetry()
    t.clock.update(offset=500, rtt=20)           # heure du PC = heure du téléphone + 500
    t.frame_sent(1, t_cap=1000, t_enc=1006, t_send=1007, size=20_000)
    t.frames_shown([[1, 520, 524, 530]])         # en heure du PC : reçu à 1020, décodé à 1024, affiché à 1030
    m = t.window[0][1]
    assert (m["enc"], m["transit"], m["dec"], m["show"], m["total"]) == (6, 13, 4, 6, 30)


def test_image_du_futur_ecartee():
    t = Telemetry()
    t.clock.update(offset=0, rtt=20)
    t.frame_sent(1, t_cap=5000, t_enc=5001, t_send=5002, size=1)
    t.frames_shown([[1, 100, 101, 102]])         # horloge incohérente : latence négative, on ne la compte pas
    assert "total" not in t.window[0][1] and t.totals == []


def test_valeurs_aberrantes_ignorees():
    t = Telemetry()
    t.clock.update(0, 10)
    t.frame_sent(1, 100, 105, 106, 10)
    t.frames_shown([[1, 150, 155, 160], ["x"], [99, 1, 2, 3], [1, 150, 155, 160]])   # illisible, inconnue, déjà comptée
    assert t.n_shown == 1


def test_latence_sans_horloge_connue():
    t = Telemetry()
    t.frame_sent(1, 100, 105, 106, 10)
    t.frames_shown([[1, 150, 155, 160]])
    m = t.window[0][1]
    assert "total" not in m and m["dec"] == 5


def test_images_ignorees_et_debit():
    t = Telemetry()
    t.clock.update(0, 10)
    base = telemetry.now_ms()
    for n in range(1, 21):
        t.frame_sent(n, base, base + 2, base + 3, 12_500)
    t.frames_shown([[n, base + 10, base + 12, base + 15] for n in range(1, 11)])   # 10 affichées sur 20
    s = t.summary()
    assert s["images"] == 20 and s["affichees"] == 10 and s["ignorees"] == 50
    snap = t.snapshot()
    assert snap["kbps"] == round(20 * 12_500 * 8 / 1000 / 2) and snap["skipped"] == 5


def test_bilan_et_evenements():
    t = Telemetry()
    t.event("encodeur h264_nvenc")
    s = t.summary()
    assert s["bascules"] == ["encodeur h264_nvenc"] and s["latence_p95"] is None and s["cadence"] is None


def test_la_memoire_est_bornee():
    t = Telemetry()
    for n in range(telemetry.KEEP + 500):
        t.frame_sent(n, 0, 1, 2, 1)
    assert len(t.sent) <= telemetry.KEEP


# ---- Tailscale ----
STATUS = {"BackendState": "Running", "Self": {"KeyExpiry": "2027-01-19T10:00:00Z", "DNSName": "pc.tail.ts.net."},
          "Peer": {"a": {"TailscaleIPs": ["100.64.0.2"], "CurAddr": "82.1.2.3:41641", "Online": True},
                   "b": {"TailscaleIPs": ["100.1.1.1"], "CurAddr": "", "Relay": "par", "Online": True, "Active": True},
                   "c": {"TailscaleIPs": ["100.2.2.2"], "CurAddr": "", "Relay": "", "PeerRelay": "100.9.9.9:4000", "Online": True, "Active": True},
                   "d": {"TailscaleIPs": ["100.3.3.3"], "Online": False},
                   "e": {"TailscaleIPs": ["100.4.4.4"], "CurAddr": "", "Relay": "par", "Online": True, "Active": False}}}


def test_trajet_tailscale():
    assert tailnet.peer_path(STATUS, "100.64.0.2") == "direct"
    assert tailnet.peer_path(STATUS, "100.1.1.1") == "relay"
    assert tailnet.peer_path(STATUS, "100.2.2.2") == "peer_relay"
    assert tailnet.peer_path(STATUS, "100.3.3.3") == "offline"
    assert tailnet.peer_path(STATUS, "100.4.4.4") == "unknown"    # au repos : le relais de rattachement ne dit rien du trajet réel
    assert tailnet.peer_path(STATUS, "100.9.9.9") == "unknown"
    assert tailnet.peer_path({"BackendState": "Stopped"}, "100.64.0.2") == "unknown"


def test_lecture_prudente_des_formats_inattendus():
    for bad in (None, {}, {"Peer": None}, {"Peer": {"x": None}}, {"Peer": {"x": {"TailscaleIPs": None}}}, {"Peer": []}, "texte"):
        assert tailnet.peer_path(bad, "100.1.1.1") == "unknown"
        assert tailnet.key_days_left(bad) is None


def test_nature_du_trajet_et_chiffrement():
    assert tailnet.route_kind("192.168.1.50", STATUS) == {"kind": "wifi", "encrypted": False}   # Wi-Fi local : en clair
    assert tailnet.route_kind("100.64.0.2", STATUS) == {"kind": "direct", "encrypted": True}
    assert tailnet.route_kind("127.0.0.1", None)["encrypted"] is False
    assert tailnet.route_kind("n'importe quoi", None)["kind"] == "unknown"


def test_echeance_de_la_cle():
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert tailnet.key_days_left(STATUS, now) == 30
    assert tailnet.key_days_left({"Self": {"KeyExpiry": None}}) is None                # expiration désactivée
    assert tailnet.key_days_left({"Self": {"KeyExpiry": "0001-01-01T00:00:00Z"}}) is None
    assert tailnet.key_days_left({"Self": {"KeyExpiry": "pas une date"}}) is None


# ---- Diagnostic copiable ----
def test_diagnostic_sans_aucun_secret(monkeypatch):
    from app import diagnostic
    monkeypatch.setattr(diagnostic, "graphics_cards", lambda: ["NVIDIA GeForce RTX 4070 (pilote 31.0.15.5222)"])
    secret = "k3Yz9Qw8Lm2Xp4Vb7Nc1Rt6Hs5Jd0Fa"
    stats = {"capture": "carte graphique", "encoder": f"h264_nvenc token={secret}", "fps": 58, "target": 60, "skipped": 1, "kbps": 2400,
             "enc": 4.0, "transit": 20.0, "dec": 9.0, "total": 38.0, "jitter": 3.1, "rtt": 31}
    text = diagnostic.report({"ui": "1778000000", "apk": "7"}, stats, {"state": "on", "days": 42, "kind": "direct"})
    for forbidden in (secret, "192.168.1.20", "100.64.0.1", "token=h264"):
        assert forbidden not in text
    assert "Tailscale, liaison directe" in text and "42 jours" in text and "58" in text
    assert "pilote 31.0.15.5222" in text          # une version de pilote n'est pas une adresse


def test_nettoyage_des_secrets():
    from app import diagnostic
    chemin = "C:" + "\\Users\\bob\\Hover"   # écrit en deux morceaux : la vérification de la copie publique refuse tout chemin personnel écrit en clair
    sale = rf"GET /api/x?token=abcDEF123456 puis 192.168.1.20:8000 et 100.64.0.1, {chemin}, clé aaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    propre = diagnostic.scrub(sale)
    assert "abcDEF123456" not in propre and "192.168" not in propre and "100.80" not in propre and "bob" not in propre and "aaaaaaaaaaaa" not in propre


def test_diagnostic_dit_l_anciennete_des_mesures_ou_leur_absence(monkeypatch):
    from app import diagnostic
    monkeypatch.setattr(diagnostic, "graphics_cards", lambda: [])
    vide = diagnostic.report({}, {}, {"kind": "direct"})
    assert "aucune, ouvre d'abord une fenêtre" in vide
    avec = diagnostic.report({}, {"fps": 55, "target": 60, "age": 12}, {"kind": "direct"})
    assert "il y a 12 s" in avec and "aucune" not in avec


SORTIE_NETCHECK = """2026/12/20 20:32:30 portmap: ...adresse du routeur ici...

Report:
\t* Time: 2026-12-20 20:32:30.8979112+01:00
\t* UDP: true
\t* IPv4: yes, 203.0.113.5:41641
\t* MappingVariesByDestIP: false
\t* PortMapping: UPnP
\t* Nearest DERP: Paris
\t* DERP latency:
\t\t- par: 3.1ms   (Paris)
\t\t- lhr: 10.5ms  (London)
"""


def test_test_reseau_tailscale_resume_sans_adresse():
    from app import diagnostic, tailnet
    net = tailnet.parse_netcheck(SORTIE_NETCHECK)
    assert net == {"udp": True, "nat_easy": True, "portmap": "UPnP", "nearest": "Paris", "nearest_ms": 3.1}
    txt = diagnostic.report({}, {}, {"kind": "direct", "net": {**net, "age_min": 4}})
    assert "UDP autorisé" in txt and "facile" in txt and "UPnP" in txt and "Paris (3 ms)" in txt and "203.0.113" not in txt
    assert "en cours ou indisponible" in diagnostic.report({}, {}, {"kind": "direct"})
    assert tailnet.parse_netcheck("erreur") is None
    dur = tailnet.parse_netcheck(SORTIE_NETCHECK.replace("false", "true"))
    assert dur["nat_easy"] is False and "relais" in diagnostic.report({}, {}, {"net": {**dur, "age_min": 1}})


def test_les_a_coups_ne_comptent_que_pendant_un_mouvement_continu():
    t = Telemetry()
    t.clock.update(0.0, 10.0)
    # images capturées toutes les 16 ms, puis un trou de 120 ms, puis un long silence (écran fixe : ne compte pas)
    instants = [0, 16, 32, 152, 168, 2000]
    for n, c in enumerate(instants):
        t.frame_sent(n, c, c + 2, c + 2, 1000)
    t.frames_shown([[n, c + 10, c + 12, c + 14] for n, c in enumerate(instants)])
    s = t.snapshot()
    assert s["mouvement"] == 4                      # 5 écarts, dont le dernier (1,8 s) est ignoré
    assert s["ecarts"]["cap"] == [1, 1, 0] and s["ecarts"]["show"] == [1, 1, 0]
    assert t.summary()["ecarts"] == s["ecarts"]
