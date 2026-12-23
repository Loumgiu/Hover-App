"""Fenêtre Hover du PC (/pc) : associer un téléphone, retirer un téléphone. Réservée au PC lui-même."""
import asyncio
import io
import ipaddress
import platform
import time
from pathlib import Path
from urllib.parse import quote

import segno
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from . import tailnet

STATIC = Path(__file__).resolve().parent.parent / "static"


def is_local(request: Request) -> bool:
    """Vrai si la demande vient de ce PC. Le nom d'hôte est contrôlé aussi : un site web ouvert sur le PC ne peut pas se faire passer pour lui."""
    server, client = (request.scope.get("server") or ("", 0))[0], request.client.host if request.client else ""
    mine = {"127.0.0.1", "::1"}
    try:
        mine.add(str(ipaddress.ip_address(server)))   # une adresse IP seulement, jamais un nom : un nom peut être détourné
    except ValueError:
        pass
    return client in mine and (request.url.hostname or "") in mine | {"localhost"}


def make_router(devices, diagnostic=None, suivi=None, tls=None) -> APIRouter:
    """devices : fonction qui renvoie le registre des téléphones. diagnostic : fonction asynchrone qui renvoie le rapport à copier."""
    r, cache = APIRouter(include_in_schema=False), {"at": -1e9, "ts": None, "net": "absent"}

    def guard(request: Request) -> None:
        # l'en-tête maison interdit les requêtes venues d'un autre site (le navigateur demanderait d'abord l'autorisation)
        if not is_local(request) or request.headers.get("x-hover-pc") != "1":
            raise HTTPException(status_code=403, detail="Réservé au PC")

    async def addresses(request: Request) -> dict:
        port = (request.scope.get("server") or ("", 8000))[1]
        if time.monotonic() - cache["at"] > (30 if cache["net"] == "on" else 4):   # en cours d'installation : la fenêtre suit
            def ask():
                cli = tailnet.find_cli()
                days = tailnet.key_days_left(tailnet.read_status(cli, ttl=60)) if cli else None
                try:
                    return tailnet.get_ip(cli) if cli else None, tailnet.state(cli), days
                except tailnet.TailscaleError:
                    return None, tailnet.state(cli), days
            (cache["ts"], cache["net"], cache["days"]), cache["at"] = await asyncio.to_thread(ask), time.monotonic()
        return {"lan": f"{tailnet.lan_ip()}:{port}", "ts": f"{cache['ts']}:{port}" if cache["ts"] else None, "net": cache["net"],
                "key_days": cache.get("days")}

    @r.get("/pc")
    async def page(request: Request):
        if not is_local(request):
            raise HTTPException(status_code=403, detail="Réservé au PC")
        return FileResponse(STATIC / "pc.html", headers={"Cache-Control": "no-cache", "X-Frame-Options": "DENY"})

    @r.get("/pc/state")
    async def state(request: Request):
        guard(request)
        d = devices()
        online = {a[0] for a in d.access.values() if a[1] > d.clock()}
        return {"pc": platform.node(), **await addresses(request), "legacy": d.legacy, "left": d.pairing_left(),
                "devices": [{k: x[k] for k in ("id", "name", "bio", "created", "seen")} | {"online": x["id"] in online} for x in d.items]}

    @r.post("/pc/pair")
    async def pair(request: Request):
        guard(request)
        adr, code = await addresses(request), devices().start_pairing()
        hosts = ",".join(h for h in (adr["ts"], adr["lan"]) if h)   # Tailscale d'abord : chiffré, et valable partout

        pin = f"&f={tls()}" if tls and tls() else ""   # empreinte du certificat : le téléphone la lit sur l'écran du PC, pas sur le réseau

        def qr(host):   # tout est après « # » : rien de tout cela n'est envoyé sur le réseau ni écrit dans un journal
            buf = io.BytesIO()
            segno.make(f"http://{host}/pair#c={code}&h={quote(hosts)}&n={quote(platform.node())}{pin}", error="m").save(
                buf, kind="svg", xmldecl=False, svgns=True, border=2, dark="#0b2c35", light="#ffffff", omitsize=True)
            return buf.getvalue().decode()
        return {"code": code, "left": devices().pairing_left(), "qr": {"lan": qr(adr["lan"]), "ts": qr(adr["ts"]) if adr["ts"] else None}}

    @r.get("/pc/diagnostic")
    async def diag(request: Request):
        guard(request)
        if diagnostic is None:
            raise HTTPException(status_code=404, detail="Diagnostic indisponible")
        return {"text": await diagnostic()}

    @r.get("/pc/suivi")
    async def follow(request: Request):
        """Séances suivies : comment l'image est arrivée sur le téléphone."""
        guard(request)
        return {"seances": suivi().view() if suivi else []}

    @r.delete("/pc/suivi")
    async def forget(request: Request):
        guard(request)
        suivi().clear()
        if text := suivi().dump():
            await asyncio.to_thread(suivi().write, text)
        return {}

    @r.post("/pc/tailscale")
    async def tailscale(request: Request):
        guard(request)
        if not await asyncio.to_thread(tailnet.open_app):
            raise HTTPException(status_code=404, detail="Tailscale n'est pas installé sur ce PC")
        return {}

    @r.get("/pc/store.svg")
    async def store(request: Request):
        """QR code vers Tailscale sur le Play Store."""
        if not is_local(request):
            raise HTTPException(status_code=403, detail="Réservé au PC")
        buf = io.BytesIO()
        segno.make("https://play.google.com/store/apps/details?id=com.tailscale.ipn", error="m").save(buf, kind="svg", border=2, dark="#0b2c35", light="#ffffff", omitsize=True)
        return Response(buf.getvalue(), media_type="image/svg+xml")

    @r.post("/pc/cancel")
    async def cancel(request: Request):
        guard(request)
        devices().cancel_pairing()
        return {}

    @r.delete("/pc/devices/{device_id}")
    async def remove(device_id: str, request: Request):
        guard(request)
        if not devices().remove(device_id):
            raise HTTPException(status_code=404, detail="Téléphone introuvable")
        return {}

    @r.post("/pc/legacy")
    async def legacy(request: Request):
        guard(request)
        devices().set_legacy(bool((await request.json()).get("on")))
        return {}

    @r.get("/pair")
    async def phone_page():
        """Ouverte par le QR code sur le téléphone : installer l'application, puis associer."""
        return FileResponse(STATIC / "pair.html", headers={"Cache-Control": "no-cache", "Referrer-Policy": "no-referrer"})

    return r
