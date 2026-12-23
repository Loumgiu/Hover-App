"""Commandes du pavé : deux voies (UDP avec pertes, WebSocket fiable), un seul résultat."""
import asyncio

from app import main


def executer(messages, monkeypatch, panne=None):
    faits = []

    def faux(msg, hwnd):
        if msg.get("t") == panne:
            raise OSError("refusé")
        faits.append(msg)
    monkeypatch.setattr(main, "_handle_input", faux)

    async def scenario():
        q = asyncio.Queue()
        for m in messages:
            q.put_nowait(m)
        tache = asyncio.create_task(main._run_inputs(q, 1, main.PadPath()))
        while not q.empty():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        tache.cancel()
    asyncio.run(scenario())
    return faits


def m(k, x, y, t="rmove", **kw):
    return {"t": t, "k": k, "X": x, "Y": y, **kw}


def total(faits):
    return sum(f["dx"] for f in faits if f["t"] == "rmove"), sum(f["dy"] for f in faits if f["t"] == "rmove")


def test_pertes_doublons_et_desordre_donnent_le_bon_trajet(monkeypatch):
    faits = executer([m(1, 5, 0), m(4, 20, 8), m(3, 15, 4), m(4, 20, 8), m(6, 30, 10)], monkeypatch)
    assert total(faits) == (30, 10)


def test_le_clic_attend_le_deplacement_perdu(monkeypatch):
    faits = executer([m(1, 5, 0), m(3, 40, 7, "cclick", button="left"), m(2, 25, 3)], monkeypatch)
    assert [f["t"] for f in faits] == ["rmove", "rmove", "cclick"] and total(faits) == (40, 7)


def test_ancien_format_et_messages_abimes(monkeypatch):
    faits = executer([{"t": "rmove", "dx": 3, "dy": 1}, m("x", 1, 1), m(2, float("nan"), 0), {"t": "text", "text": "a"}], monkeypatch)
    assert [f["t"] for f in faits] == ["rmove", "text"] and total(faits) == (3, 1)


def test_une_action_refusee_ne_coupe_pas_les_suivantes(monkeypatch):
    assert [f["t"] for f in executer([{"t": "key", "keys": ["a"]}, {"t": "text", "text": "b"}], monkeypatch, panne="key")] == ["text"]
