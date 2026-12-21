"""Transport UDP (WebRTC « canal de données ») pour les images vidéo.

Pourquoi : sur une liaison TCP (WebSocket), une seule perte de paquet bloque tout ce qui suit le temps de la retransmission : à-coups en 4G.
Ici les images vidéo légères partent par un canal NON fiable et non ordonné : une image perdue est simplement oubliée, la suivante arrive à l'heure,
et le rafraîchissement progressif de l'encodeur répare l'image en moins d'une seconde.

Ce qui reste sur le WebSocket (fiable) : tout le contrôle (JSON, accusés de réception, pointeur, saisie), les images JPEG nettes et les grosses images
(première image vidéo, changement de taille). Pour garder l'ordre entre les deux voies, dès qu'une image part par le WebSocket, les suivantes y restent
jusqu'à ce que le téléphone l'ait accusée.
"""
import asyncio
import logging
import random

log = logging.getLogger("uvicorn.error")

MAX_UDP = 48_000          # au-delà : WebSocket (un seul paquet perdu fait perdre tout le message)
MAX_BUFFERED = 96_000     # le téléphone n'avale pas : on jette plutôt que d'accumuler du retard
OPEN_TIMEOUT = 6.0
TEST_LOSS = 0.0           # tests seulement : part d'images jetées au hasard avant l'envoi (perte simulée)


def available() -> bool:
    try:
        import aiortc  # noqa: F401
        return True
    except ImportError:
        return False


class RtcLink:
    """Une liaison UDP avec un téléphone. Le WebSocket sert à la mise en relation (signalisation)."""

    def __init__(self):
        self.pc = None
        self.channel = None
        self.sent = self.dropped = self.too_big = 0
        self.opened = asyncio.Event()

    @property
    def is_open(self) -> bool:
        return self.channel is not None and self.channel.readyState == "open"

    async def answer(self, sdp: str) -> str:
        """Reçoit l'offre du téléphone, renvoie la réponse (adresses du PC comprises)."""
        from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))   # pas de serveur STUN : réseau local ou Tailscale uniquement, rien ne sort vers Internet

        @self.pc.on("datachannel")
        def on_channel(ch):
            if ch.label == "v":
                self.channel = ch
                if ch.readyState == "open":
                    self.opened.set()
                ch.on("open", self.opened.set)

        @self.pc.on("connectionstatechange")
        async def on_state():
            if self.pc and self.pc.connectionState in ("failed", "closed"):
                self.opened.clear()

        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        await self.pc.setLocalDescription(await self.pc.createAnswer())
        return self.pc.localDescription.sdp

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
            self.channel.send(data)
        except Exception as e:                           # canal en train de se fermer
            log.info("[udp] envoi impossible (%s)", e)
            return False
        self.sent += 1
        return True

    async def close(self):
        pc, self.pc, self.channel = self.pc, None, None
        if pc is not None:
            try:
                await pc.close()
            except Exception:
                pass

    def info(self) -> dict:
        return {"on": self.is_open, "sent": self.sent, "dropped": self.dropped}
