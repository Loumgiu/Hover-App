"""Les connexions acceptées par le serveur envoient les petits messages tout de suite (pas d'attente de l'algorithme de Nagle)."""
import asyncio
import socket
import sys

import pytest

from app import netopt


@pytest.mark.skipif(sys.platform != "win32", reason="Proactor : Windows seulement")
def test_nodelay_actif_sur_les_connexions_acceptees():
    assert netopt.enable_nodelay() is True and netopt.enable_nodelay() is True   # sans effet de bord si appelé deux fois

    async def main():
        vu = {}

        async def h(r, w):
            s = w.get_extra_info("socket")
            vu["nodelay"] = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
            w.close()

        srv = await asyncio.start_server(h, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        await asyncio.sleep(0.3)
        w.close()
        srv.close()
        return vu

    assert asyncio.run(main())["nodelay"] == 1
