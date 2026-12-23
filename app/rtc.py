"""Transport UDP (WebRTC « canal de données ») pour les images vidéo.

Pourquoi : sur une liaison TCP (WebSocket), une seule perte de paquet bloque tout ce qui suit le temps de la retransmission : à-coups en 4G.
Ici les images vidéo légères partent par un canal NON fiable et non ordonné : une image perdue est simplement oubliée, la suivante arrive à l'heure,
et le téléphone la redemande par la liaison fiable (« nack ») ou réclame une image complète.
Dans l'autre sens, le téléphone y envoie les déplacements du pointeur : chacun porte le total du chemin parcouru, une perte se rattrape donc au suivant.

Les images JPEG nettes, les grosses images vidéo et les images redemandées passent par un second canal, fiable, de la même liaison UDP.
Le WebSocket garde le contrôle (JSON, accusés de réception, pointeur, saisie) et sert de secours pour les images si la liaison UDP ne répond plus.
Pour garder l'ordre, dès qu'une image part par une voie fiable, les suivantes y restent jusqu'à ce que le téléphone l'ait accusée.
"""
import asyncio
import json
import logging
import random
import time

from app import fec

log = logging.getLogger("uvicorn.error")

MAX_UDP = 48_000          # au-delà : WebSocket (un seul paquet perdu fait perdre tout le message)
MAX_BIG = 250_000         # plus grande image acceptée par le canal fiable (limite des navigateurs : 256 Ko)
MAX_BUFFERED = 96_000     # le téléphone n'avale pas : on jette plutôt que d'accumuler du retard
MAX_SOUND = 3_000         # octets de son en attente (~80 ms)
OPEN_TIMEOUT = 6.0
MIN_RATE = 600_000        # octets/s toujours permis, même après une perte (4,8 Mbit/s) ; au-delà, la fenêtre s'ouvre tant que le réseau suit
MAX_RATE = 6_000_000      # octets/s au plus (48 Mbit/s)
MIN_WINDOW, MAX_FLOOR = 16_000, 250_000   # bornes de la fenêtre garantie (octets « en vol ») : trop grande, les rafales débordent d'une 4G lente et se perdent
RTO_START = 0.5           # tant que l'aller-retour n'est pas mesuré : d'origine 3 s, une perte dès l'ouverture figeait l'image d'autant
RTO_MIN = 0.2             # secondes avant de considérer un paquet perdu quand plus rien ne revient
SPARE_MIN, SPARE_MAX = 0.10, 0.15   # part de données de secours (1 morceau au moins). Peu : en 5G réelle elles réparent rarement, et sur un réseau saturé elles aggravent la file
BEAT, BEAT_GAP = 0.1, 0.3  # secondes entre deux battements ; silence à noter
TEST_LOSS = 0.0           # tests seulement : part d'images jetées au hasard avant l'envoi (perte simulée)


def available() -> bool:
    try:
        import aiortc  # noqa: F401
        return True
    except ImportError:
        return False


class Pace:
    """Vitesse d'envoi garantie. Une grosse image (changement de plan, image nette) doit passer vite : tant que des données attendent et que le trajet
    ne s'allonge pas, on accélère ; dès qu'il s'allonge (la 4G/5G met en file), on ralentit franchement ; après une simple perte, un peu."""

    def __init__(self):
        self.rate, self.best, self.last, self.up_at, self.down_at, self.cwnd = MIN_RATE, None, None, 0.0, 0.0, 0

    def window(self) -> int:
        return min(MAX_FLOOR, max(MIN_WINDOW, int((self.best or 0.04) * self.rate)))

    def slow(self) -> bool:
        return self.last is not None and self.last > self.best * 1.5 + 0.02

    def trip(self, r: float, now: float) -> None:
        self.best = r if self.best is None else min(r, self.best * 1.002)   # remonte doucement si le trajet change
        self.last = r
        if self.slow():
            self._down(now, 0.75)

    def lost(self, cwnd: int, now: float) -> None:
        if cwnd < self.cwnd:                       # la bibliothèque vient de réduire sa fenêtre : perte
            self._down(now, 0.9)

    def _down(self, now: float, k: float) -> None:
        if now - self.down_at > max(0.05, self.best or 0):
            self.rate, self.down_at = max(MIN_RATE, self.rate * k), now

    def backlog(self, now: float) -> None:
        """Des données attendent, retenues par la fenêtre."""
        if not self.slow() and now - self.up_at > max(0.01, self.best or 0.04) and now - self.down_at > 0.1:
            self.rate, self.up_at = min(MAX_RATE, self.rate * 1.6), now


def tune(sctp) -> None:
    """Règle la liaison pour de la vidéo en direct. D'origine, SCTP est fait pour des fichiers : après une seule perte (courante en 4G/5G) il n'envoie
    plus que quelques paquets par aller-retour, et peut attendre 1 seconde entière avant de repartir : l'image se figeait d'autant.
    Ici le débit est déjà tenu par la régulation de Hover et par les accusés de réception : on garde donc toujours une fenêtre suffisante."""
    try:
        plain_transmit, plain_rto = sctp._transmit, sctp._update_rto
        pace = Pace()

        async def transmit():
            while True:
                pace.lost(sctp._cwnd, time.monotonic())
                sctp._cwnd = pace.cwnd = max(sctp._cwnd, pace.window())
                before = len(sctp._outbound_queue)
                await plain_transmit()             # n'envoie que 4 paquets par appel : on continue tant qu'il reste de la place
                if not sctp._outbound_queue or len(sctp._outbound_queue) >= before:
                    if sctp._outbound_queue:
                        pace.backlog(time.monotonic())
                    return

        def update_rto(r):
            plain_rto(r)
            pace.trip(r, time.monotonic())
            sctp._rto = min(max(RTO_MIN, sctp._srtt + 4 * sctp._rttvar), 1.0)

        sctp._transmit, sctp._update_rto = transmit, update_rto
        sctp._cwnd, sctp._rto = max(sctp._cwnd, pace.window()), RTO_START
    except AttributeError as e:                    # bibliothèque modifiée par une mise à jour : on garde son réglage d'origine
        log.info("[udp] réglage temps réel indisponible (%s)", e)


class RtcLink:
    """Une liaison UDP avec un téléphone. Le WebSocket sert à la mise en relation (signalisation)."""

    def __init__(self, on_message=None):
        self.on_message = on_message   # petits messages du téléphone (déplacements du pointeur)
        self.pc = None
        self.channel = self.big = None
        self.sent = self.dropped = self.too_big = 0
        self.shards = False            # le téléphone sait lire les images en morceaux
        self.spare, self.serial = SPARE_MIN, 0
        self.beats = self.beat_n = 0
        self.beat_at, self.gaps = 0.0, []
        self.opened = asyncio.Event()

    @property
    def is_open(self) -> bool:
        return self.channel is not None and self.channel.readyState == "open"

    async def answer(self, sdp: str) -> str:
        """Reçoit l'offre du téléphone, renvoie la réponse (adresses du PC comprises)."""
        from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
        await self.close()                 # reprise après une coupure : l'ancienne liaison laisse la place
        pc = self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))   # pas de serveur STUN : réseau local ou Tailscale uniquement, rien ne sort vers Internet

        @pc.on("datachannel")
        def on_channel(ch):
            if self.pc is not pc:                         # liaison déjà remplacée
                return
            if ch.label in ("v", "a"):                    # images ; « a » : le son, sur sa propre liaison
                self.channel = ch
                if ch.readyState == "open":
                    self.opened.set()
                ch.on("open", self.opened.set)
                if self.on_message:
                    ch.on("message", self.on_message)
            elif ch.label == "b":
                self.big = ch                          # canal fiable et ordonné : grosses images et images redemandées

        @pc.on("connectionstatechange")
        async def on_state():
            if self.pc is pc and pc.connectionState in ("failed", "closed"):
                self.opened.clear()

        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        if pc.sctp is not None:
            tune(pc.sctp)
        await pc.setLocalDescription(await pc.createAnswer())
        return pc.localDescription.sdp

    def send(self, data: bytes) -> bool:
        """Envoie une image par le canal UDP. False : il faut passer par le WebSocket."""
        if not self.is_open or len(data) > MAX_UDP:
            self.too_big += len(data) > MAX_UDP
            return False
        if TEST_LOSS and random.random() < TEST_LOSS:
            self.dropped += 1
            return True                                  # « perdue » en route
        if self.channel.bufferedAmount > MAX_BUFFERED:
            self.dropped += 1
            return True                                  # trop de retard : jetée (l'image suivante est plus fraîche)
        try:
            if self.shards:
                pieces = fec.split(data, self.spare, self.serial)
                self.serial += len(pieces)
                for p in pieces:
                    self.channel.send(p)
            else:
                self.channel.send(data)
        except Exception as e:                           # canal en train de se fermer
            log.info("[udp] envoi impossible (%s)", e)
            return False
        self.sent += 1
        return True

    def losses(self, got: int, lost: int) -> None:
        """Pertes vues par le téléphone ces 2 dernières secondes : on règle la part de secours. Monte tout de suite, redescend doucement."""
        if got + lost < 20:
            return
        want = min(SPARE_MAX, max(SPARE_MIN, 4 * lost / (got + lost)))
        self.spare = want if want > self.spare else max(want, self.spare * 0.9)

    @property
    def idle(self) -> bool:
        """Rien n'attend : le réseau écoule tout ce qu'on lui donne."""
        return self.channel is not None and self.channel.bufferedAmount == 0

    def send_sound(self, data: bytes) -> bool:
        """Morceau de son. Le téléphone n'en reçoit plus : on jette, un vieux son ne sert à rien. False : pas de liaison UDP, il faut passer par le WebSocket."""
        if not self.is_open:
            return False
        if self.channel.bufferedAmount > MAX_SOUND:
            self.dropped += 1
            return True
        try:
            self.channel.send(data)
        except Exception as e:
            log.info("[udp] son impossible (%s)", e)
            return False
        self.sent += 1
        return True

    def send_big(self, data: bytes) -> bool:
        """Grosse image, ou image redemandée. Un paquet perdu est renvoyé seul et vite, là où le WebSocket (TCP) peut se bloquer plusieurs secondes en 4G/5G.
        False : il faut passer par le WebSocket."""
        if self.big is None or self.big.readyState != "open" or len(data) > MAX_BIG or self.big.bufferedAmount > 4 * MAX_BIG:
            return False
        try:
            self.big.send(data)
        except Exception as e:
            log.info("[udp] envoi impossible (%s)", e)
            return False
        return True

    def beat(self) -> None:
        """Petit battement régulier : le téléphone y voit si ce sens de la liaison se bloque, même quand aucune image ne part."""
        if self.is_open and self.channel.bufferedAmount < MAX_BUFFERED:
            self.beats += 1
            try:
                self.channel.send(json.dumps({"b": self.beats, "s": round(time.time(), 3)}))
            except Exception:                            # canal en train de se fermer
                pass

    def heard(self, n: int, fresh: bool = False) -> None:
        """Battement du téléphone. fresh : il était en veille ou occupé, le silence qui précède ne vient pas du réseau."""
        now = time.time()
        if n <= self.beat_n:                             # arrivé dans le désordre
            return
        if self.beat_at and not fresh and now - self.beat_at > BEAT_GAP and len(self.gaps) < 50:
            self.gaps.append((self.beat_at, round((now - self.beat_at) * 1000), n - self.beat_n - 1))
        self.beat_at, self.beat_n = now, n

    def take_gaps(self) -> list:
        gaps, self.gaps = self.gaps, []
        return gaps

    async def close(self):
        pc, self.pc, self.channel, self.big = self.pc, None, None, None
        self.beat_n, self.beat_at = 0, 0.0               # le téléphone recompte ses battements à chaque liaison
        self.opened.clear()
        if pc is not None:
            try:
                await pc.close()
            except Exception:
                pass

    def health(self) -> str:
        """État de la liaison, pour le journal quand le téléphone ne répond plus."""
        try:
            s = self.pc.sctp
            return (f"udp {self.pc.connectionState}, grosses images en attente {self.big.bufferedAmount if self.big else 0} o, images {self.channel.bufferedAmount if self.channel else 0} o, "
                    f"en vol {s._flight_size} o, fenêtre {s._cwnd} o, délai de renvoi {s._rto:.2f} s")
        except Exception:                                # liaison absente ou en cours de fermeture
            return "udp absent"

    def info(self) -> dict:
        return {"on": self.is_open, "sent": self.sent, "dropped": self.dropped}
