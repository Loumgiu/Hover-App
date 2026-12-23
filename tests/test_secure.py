"""Liaison chiffrée : un seul port pour les deux, portier devant le clair, et le relais Java de l'application contre le vrai serveur."""
import asyncio
import hashlib
import json
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, Request, WebSocket

from app import devices, secure

ROOT = Path(__file__).parent.parent


def petit_hover():
    app = FastAPI()

    @app.get("/api/status")
    async def status(request: Request):
        return {"scheme": request.url.scheme, "client": request.client.host}

    @app.post("/api/login")
    async def login(request: Request):
        return {"size": len(await request.body())}

    @app.websocket("/ws")
    async def ws(w: WebSocket):
        await w.accept()
        await w.send_text(w.url.scheme)
        await w.close()
    return app


@pytest.fixture(scope="module")
def serveur(tmp_path_factory):
    cert, empreinte = secure.load_cert(tmp_path_factory.mktemp("tls") / ".tls.pem")
    s = secure.Server(uvicorn.Config(secure.Guard(petit_hover()), host="127.0.0.1", port=0, log_level="warning"), cert)
    fil = threading.Thread(target=s.run, daemon=True)
    fil.start()
    while not s.started:
        time.sleep(0.02)
    yield s, s.port, empreinte, cert
    s.should_exit = True
    fil.join(5)


def lire(url, data=None):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with urllib.request.urlopen(urllib.request.Request(url, data=data), context=ctx if url.startswith("https") else None, timeout=5) as r:
        return json.load(r)


def test_le_meme_port_sert_le_chiffre_et_le_clair(serveur):
    s, port, empreinte, _ = serveur
    assert lire(f"http://127.0.0.1:{port}/api/status")["scheme"] == "http"
    assert lire(f"https://127.0.0.1:{port}/api/status") == {"scheme": "https", "client": "127.0.0.1"}
    pem = ssl.get_server_certificate(("127.0.0.1", port))
    assert hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() == empreinte
    from websockets.sync.client import connect
    ctx = ssl._create_unverified_context()
    with connect(f"wss://127.0.0.1:{port}/ws", ssl=ctx) as w:
        assert w.recv() == "wss"
    with connect(f"ws://127.0.0.1:{port}/ws") as w:
        assert w.recv() == "ws"
    for _ in range(150):   # les connexions fermées sont bien décomptées
        lire(f"https://127.0.0.1:{port}/api/status")
    time.sleep(0.3)
    assert s.held() <= 1


def test_certificat_conserve(tmp_path):
    a = secure.load_cert(tmp_path / ".tls.pem")[1]
    assert secure.load_cert(tmp_path / ".tls.pem")[1] == a != secure.load_cert(tmp_path / "autre.pem")[1]


def test_clair_seulement_depuis_le_pc_ou_tailscale():
    assert secure.trusted("127.0.0.1", "127.0.0.1") and secure.trusted("::1", "::1") and secure.trusted("192.168.1.10", "192.168.1.10")
    assert secure.trusted("100.101.1.2", "100.80.3.4") and secure.trusted("fd7a:115c:a1e0::1", "fd7a:115c:a1e0::2")
    assert not secure.trusted("192.168.1.20", "192.168.1.10")
    assert not secure.trusted("100.101.1.2", "192.168.1.10")   # adresse 100.x venue par le réseau local
    assert not secure.trusted("::ffff:192.168.1.20", "192.168.1.10") and not secure.trusted("", "192.168.1.10")


def demander(garde, path, method="GET", client="192.168.1.20", server="192.168.1.10", scheme="http", corps=b"", kind="http"):
    envoye, morceaux = [], [{"type": "http.request", "body": corps, "more_body": False}]

    async def receive():
        return morceaux.pop(0) if morceaux else {"type": "http.disconnect"}

    async def send(m):
        envoye.append(m)
    scope = {"type": kind, "method": method, "path": path, "client": (client, 5000), "server": (server, 8000), "scheme": scheme, "headers": [], "query_string": b""}
    asyncio.run(garde(scope, receive, send))
    return envoye[0].get("status", envoye[0].get("code")) if envoye else "passe"


def test_le_portier():
    vus = []

    async def app(scope, receive, send):
        vus.append(scope["path"])
    heure = [0.0]
    g = secure.Guard(app, clock=lambda: heure[0])
    for path in ("/", "/api/status", "/api/windows", "/pc/state", "/static/index.html", "/static/fonts/../index.html", "/api/device/login"):
        assert demander(g, path) == 403, path
    assert demander(g, "/ws/0", kind="websocket", scheme="ws") == 4403 and not vus
    for path, methode in (("/pair", "GET"), ("/app.apk", "GET"), ("/api/tls", "GET"), ("/api/pair", "POST"), ("/static/fonts/a.woff2", "GET")):
        assert demander(g, path, methode) == "passe", path
    assert demander(g, "/api/windows", scheme="https") == "passe" and demander(g, "/", client="100.64.0.9", server="100.64.0.1") == "passe"
    assert demander(g, "/api/levels", "POST", scheme="https", corps=b"x" * (secure.MAX_BODY + 1)) == 413
    heure[0] = 100
    codes = [demander(g, "/api/login", "POST", scheme="https") for _ in range(secure.PER_MINUTE + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {"passe"}
    assert demander(g, "/api/login", "POST", scheme="https", client="192.168.1.21") == "passe"   # les autres ne sont pas gênés
    heure[0] = 161
    assert demander(g, "/api/login", "POST", scheme="https") == "passe"


def test_un_inconnu_ne_grille_pas_le_code_d_association(tmp_path):
    d = devices.Devices(tmp_path / "d.json")
    code = d.start_pairing()
    for _ in range(20):
        with pytest.raises(devices.PairError):
            d.pair("x", "y", True, "faux", "192.168.1.66")
    assert d.pairing_left() and d.pairing["total"] == devices.PAIR_TRIES
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    import base64
    pub = base64.b64encode(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
    assert d.pair("tel", pub, True, devices.mac(code, "pair", pub, "1", "tel"), "192.168.1.20")[0]["name"] == "tel"


def test_empreinte_annoncee_seulement_si_le_serveur_chiffre():
    from app import main
    from fastapi.testclient import TestClient
    client, avant = TestClient(main.app), main.app.state.tls
    try:
        main.app.state.tls = "ab" * 32
        assert client.get("/api/tls").json() == {"sha256": "ab" * 32}
        main.app.state.tls = None
        assert client.get("/api/tls").status_code == 404   # sans run.py, on n'annonce pas ce qu'on ne sert pas
    finally:
        main.app.state.tls = avant
    assert "q.set('f'" in (ROOT / "static/pair.html").read_text("utf-8")


def test_association_avec_empreinte(tmp_path):
    """La réponse porte l'empreinte signée avec le code, et le QR code la montre."""
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from fastapi.testclient import TestClient
    from app import main
    avant = main.app.state.tls, main.app.state.devices
    main.app.state.tls, main.app.state.devices = "cd" * 32, devices.Devices(tmp_path / "d.json")
    try:
        pc = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5000), headers={"x-hover-pc": "1"})
        code = pc.post("/pc/pair").json()["code"]
        pub = base64.b64encode(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
        r = TestClient(main.app).post("/api/pair", json={"name": "tel", "pub": pub, "bio": True, "mac": devices.mac(code, "pair", pub, "1", "tel")}).json()
        assert r["tls"] == "cd" * 32 and r["tls_mac"] == devices.mac(code, "tls", r["tls"]) and r["mac"] == devices.mac(code, "paired", r["id"])
    finally:
        main.app.state.tls, main.app.state.devices = avant


HARNAIS = """package fr.hover.app;
import java.net.*;
public class Essai {
    public static void main(String[] a) throws Exception {
        for (String pin : new String[]{a[1], "00".repeat(32), ""}) {
            Relay r = Relay.at(pin.equals(a[1]) ? 40 : pin.isEmpty() ? 42 : 41);
            r.target(pin, a[0]);
            String got;
            try {
                HttpURLConnection c = (HttpURLConnection) new URL("http://127.0.0.1:" + r.port + "/api/status").openConnection();
                c.setReadTimeout(5000);
                got = new String(c.getInputStream().readAllBytes(), "utf-8");
            } catch (java.io.IOException e) {
                got = "refus";
            }
            System.out.println(got + " " + r.stranger());
        }
    }
}
"""


def test_le_relais_de_l_application(serveur, tmp_path):
    jdk = next(iter(sorted(Path.home().glob("Android/**/bin/javac.exe"))), None) or shutil.which("javac")
    if not jdk:
        pytest.skip("pas de JDK")
    (tmp_path / "Essai.java").write_text(HARNAIS, encoding="utf-8")
    subprocess.run([str(jdk), "-encoding", "utf-8", "-d", str(tmp_path), str(ROOT / "android/src/fr/hover/app/Relay.java"), str(tmp_path / "Essai.java")], check=True)
    java = Path(jdk).with_name("java.exe" if str(jdk).endswith(".exe") else "java")
    sortie = subprocess.run([str(java), "-cp", str(tmp_path), "fr.hover.app.Essai", f"127.0.0.1:{serveur[1]}", serveur[2]], capture_output=True, text=True, timeout=40).stdout.split("\n")
    assert '"scheme":"https"' in sortie[0] and sortie[0].endswith("false")   # bonne empreinte : chiffré
    assert sortie[1] == "refus true"                                        # autre certificat : rien ne passe
    assert '"scheme":"http"' in sortie[2]                                   # PC pas à jour : comme avant
