"""Réglage de la liaison : désactive l'algorithme de Nagle sur les connexions acceptées.

Sous Windows, asyncio (boucle « Proactor ») laisse Nagle actif sur les connexions reçues : un petit message (position du pointeur, image vidéo légère)
attend alors l'accusé de réception du précédent avant de partir, ce qui ajoute jusqu'à un aller-retour réseau. Pour un flux d'images et de
commandes où chaque milliseconde compte, on envoie tout de suite."""
import socket


def enable_nodelay() -> bool:
    """À appeler une fois, avant de lancer le serveur. Renvoie True si le réglage a été appliqué."""
    try:
        from asyncio import proactor_events as pe
    except ImportError:
        return False
    cls = getattr(pe, "_ProactorSocketTransport", None)
    if cls is None or getattr(cls, "_hover_nodelay", False):
        return cls is not None

    original = cls.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        try:
            sock = self.get_extra_info("socket")
            if sock is not None and sock.family in (socket.AF_INET, socket.AF_INET6) and sock.type == socket.SOCK_STREAM:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass   # connexion déjà fermée : sans importance

    cls.__init__ = init
    cls._hover_nodelay = True
    return True
