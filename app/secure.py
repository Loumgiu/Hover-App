"""Liaison chiffrée et portier. Le PC a son propre certificat : l'application en retient l'empreinte à l'association et refuse
toute autre machine. Le même port sert le chiffré et le clair (rien à changer dans le pare-feu) ; le clair n'est accepté que
depuis ce PC et depuis Tailscale, qui chiffre déjà."""
import asyncio
import datetime
import hashlib
import ipaddress
import json
import socket
import ssl
import threading
import time
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

FILE = Path(__file__).resolve().parent.parent / ".tls.pem"   # certificat et clé privée de ce PC : à ne jamais partager
MAX_BODY = 256 * 1024
PER_MINUTE = 30        # essais de connexion par appareil
PER_DEVICE = 100       # connexions ouvertes en même temps par appareil
WAITING = 128          # connexions qui n'ont encore rien envoyé
TAILSCALE = [ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48")]
SENSITIVE = ("/api/pair", "/api/login", "/api/device/challenge", "/api/device/login")


def load_cert(path: Path = FILE) -> tuple[Path, str]:
    """Renvoie (fichier, empreinte SHA-256 du certificat) ; le crée au premier lancement."""
    try:
        cert = x509.load_pem_x509_certificate(path.read_bytes())
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(path)
    except (OSError, ValueError, ssl.SSLError):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Hover")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=2))
                .not_valid_after(now + datetime.timedelta(days=365 * 30)).sign(key, hashes.SHA256()))
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                        + cert.public_bytes(serialization.Encoding.PEM))
        tmp.replace(path)
    return path, hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def _address(host: str):
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def trusted(client: str, server: str) -> bool:
    """Vrai si le clair est acceptable : la demande vient de ce PC, ou passe par Tailscale de bout en bout."""
    a, b = _address(client), _address(server)
    if a is None or b is None:
        return False
    if a.is_loopback or a == b:
        return True
    return all(any(ip in n for n in TAILSCALE if ip.version == n.version) for ip in (a, b))


def open_path(method: str, path: str) -> bool:
    """Ce qui reste accessible en clair sur le réseau local : associer un téléphone (protégé par le code) et télécharger l'application."""
    if method in ("GET", "HEAD"):
        return path in ("/pair", "/app.apk", "/api/tls") or (path.startswith("/static/fonts/") and ".." not in path)
    return method == "POST" and path == "/api/pair"


REFUSED = """<!DOCTYPE html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Liaison protégée</title>
<body style="margin:0;min-height:100vh;display:grid;place-content:center;background:#0b2c35;color:#fff;font:18px/27px system-ui,sans-serif;padding:0 28px">
<h1 style="font-size:28px;line-height:34px">Liaison à sécuriser</h1>
<p>Ce PC n'accepte plus les connexions non chiffrées par le Wi-Fi.</p>
<p>Avec l'application : active Tailscale et rouvre ce PC une fois, ou associe de nouveau le téléphone avec le QR code. Ensuite le Wi-Fi suffira.</p>
<p>Avec un navigateur : passe par l'adresse Tailscale du PC.</p>
<button id="b" hidden onclick="HoverApp.disconnect()" style="font:inherit;padding:14px;border:0;border-radius:14px;background:#ff6a4d;color:#35100a">Retour à Mes PC</button>
<script>if (window.HoverApp) b.hidden = false</script>"""


class Guard:
    """Portier placé devant Hover : clair limité, taille des demandes limitée, essais de connexion limités."""

    def __init__(self, app, clock=time.monotonic):
        self.app, self.clock = app, clock
        self.tries: dict[str, list[float]] = {}

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        client = (scope.get("client") or ("", 0))[0]
        method, path = scope.get("method", "GET"), scope["path"]
        if scope.get("scheme") not in ("https", "wss") and not trusted(client, (scope.get("server") or ("", 0))[0]):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 4403})
            if not open_path(method, path):
                return await self._answer(send, 403, REFUSED, "text/html")
        if scope["type"] == "websocket":
            return await self.app(scope, receive, send)
        if method == "POST" and path in SENSITIVE and self._too_many(client):
            return await self._answer(send, 429, json.dumps({"detail": "Trop d'essais : attends une minute."}), "application/json")
        # le corps est lu ici, jamais au-delà de la limite
        body, more = b"", method in ("POST", "PUT", "PATCH", "DELETE")
        read = more
        while more:
            m = await receive()
            if m["type"] != "http.request":
                return
            body, more = body + m.get("body", b""), m.get("more_body", False)
            if len(body) > MAX_BODY:
                return await self._answer(send, 413, json.dumps({"detail": "Demande trop grosse"}), "application/json")
        if not read:
            return await self.app(scope, receive, send)
        given = False

        async def replay():
            nonlocal given
            if given:
                return await receive()
            given = True
            return {"type": "http.request", "body": body, "more_body": False}
        await self.app(scope, replay, send)

    def _too_many(self, client: str) -> bool:
        a = _address(client)
        if a is not None and a.is_loopback:
            return False
        now = self.clock()
        if len(self.tries) > 1000:
            self.tries = {k: v for k, v in self.tries.items() if v and now - v[-1] < 60}
        recent = [t for t in self.tries.get(client, []) if now - t < 60]
        full = len(recent) >= PER_MINUTE
        self.tries[client] = recent if full else recent + [now]
        return full

    @staticmethod
    async def _answer(send, status: int, text: str, kind: str):
        body = text.encode()
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", f"{kind}; charset=utf-8".encode()),
                    (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store"), (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})


class Server(uvicorn.Server):
    """uvicorn, mais un seul port pour le chiffré et le clair : le premier octet reçu dit lequel des deux arrive."""

    def __init__(self, config: uvicorn.Config, cert: Path):
        super().__init__(config)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_cert_chain(cert)
        self.listener: socket.socket | None = None
        self.open: dict[str, list[socket.socket]] = {}   # connexions de chaque appareil ; une connexion fermée perd son numéro
        self.waiting = threading.BoundedSemaphore(WAITING)

    async def startup(self, sockets=None):
        await self.lifespan.startup()
        if self.lifespan.should_exit:
            raise SystemExit(3)
        self.loop = asyncio.get_running_loop()
        family = socket.AF_INET6 if ":" in self.config.host else socket.AF_INET
        self.listener = socket.socket(family, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)   # personne d'autre ne peut écouter sur ce port
        self.listener.bind((self.config.host, self.config.port))
        self.listener.listen(128)
        self.port = self.listener.getsockname()[1]
        self.servers = []
        threading.Thread(target=self._accept, args=(self.listener,), daemon=True, name="hover-accueil").start()
        self.started = True

    async def shutdown(self, sockets=None):
        if self.listener:
            self.listener.close()
        await super().shutdown(sockets)

    def _accept(self, listener):
        while True:
            try:
                conn, peer = listener.accept()
            except OSError:
                if listener.fileno() < 0:
                    return
                time.sleep(0.05)   # téléphone reparti avant d'être accueilli
                continue
            host = peer[0]
            mine = [c for c in self.open.get(host, []) if c.fileno() != -1]
            if (len(mine) >= PER_DEVICE and not host.startswith("127.")) or not self.waiting.acquire(blocking=False):
                conn.close()
                continue
            self.open = {k: v for k, v in self.open.items() if any(c.fileno() != -1 for c in v)}
            self.open[host] = mine + [conn]
            threading.Thread(target=self._greet, args=(conn, host), daemon=True).start()

    def _greet(self, conn, host):
        try:
            conn.settimeout(10)
            first = conn.recv(1, socket.MSG_PEEK)
            if not first:
                raise OSError("fermée")
            conn.setblocking(False)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            asyncio.run_coroutine_threadsafe(self._adopt(conn, first == b"\x16"), self.loop)   # 0x16 : début d'un échange TLS
        except (OSError, RuntimeError):
            conn.close()
        finally:
            self.waiting.release()

    def held(self) -> int:
        """Nombre de connexions encore ouvertes."""
        return sum(c.fileno() != -1 for v in list(self.open.values()) for c in v)

    async def _adopt(self, conn, encrypted: bool):
        def protocol():
            return self.config.http_protocol_class(config=self.config, server_state=self.server_state, app_state=self.lifespan.state)
        try:
            await self.loop.connect_accepted_socket(protocol, conn, ssl=self.context if encrypted else None,
                                                    ssl_handshake_timeout=10 if encrypted else None)
        except (OSError, ssl.SSLError, asyncio.TimeoutError):
            conn.close()
