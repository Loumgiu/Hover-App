"""Serveur FastAPI : liste des fenêtres, focus, flux d'images et entrées par WebSocket."""
import asyncio
import collections
import contextlib
import json
import logging
import math
import platform
import struct
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import audio, auth, browser, browser_routes, capture, catalog, categories, devices, diagnostic, display, icons, inputs, pc_routes, pin, rtc, suivi, tailnet, telemetry, thumbs, uia, video, winapi, pclevels, perf, updater, wake, unlock

STATIC = Path(__file__).resolve().parent.parent / "static"
log = logging.getLogger("uvicorn.error")

@contextlib.asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(display.restore)   # écran resté pivoté après un arrêt brutal : on le remet comme avant
    await asyncio.to_thread(audio.restore_pc)   # son du PC resté coupé après un arrêt brutal : on le remet
    if n := await asyncio.to_thread(winapi.restore_saved_windows):   # fenêtres restées au format du téléphone : on les remet
        print(f"[fenêtres] {n} fenêtre(s) remise(s) comme avant", flush=True)
    display.start_emergency_hotkey()
    night = asyncio.create_task(_night_update())
    yield
    night.cancel()
    await asyncio.to_thread(display.restore)
    await asyncio.to_thread(winapi.restore_saved_windows)
    await asyncio.to_thread(audio.BUS.shutdown)
    await _app.state.browser.shutdown()   # ferme proprement Edge à l'arrêt du serveur


async def _night_update():
    """Option « installer automatiquement la nuit » : entre 3 h et 5 h, une fois par nuit, si une version plus récente existe."""
    done = None
    while True:
        await asyncio.sleep(1800)
        try:
            day = time.strftime("%Y-%m-%d")
            if updater.load_state().get("auto") and done != day and updater.night_due(time.localtime()):
                if (await asyncio.to_thread(updater.check, True))["available"]:
                    done = day
                    print("[mise à jour] installation de la nuit", flush=True)
                    await asyncio.to_thread(updater.install)
        except Exception as e:
            print(f"[mise à jour] nuit : {e}", flush=True)


app = FastAPI(title="Hover", lifespan=lifespan)
app.state.browser = browser.BrowserManager()
app.state.token = auth.load_token()
app.state.pin = pin.PinGate()
app.state.devices = devices.Devices()
app.state.suivi = suivi.Suivi()
app.state.tls = None     # empreinte du certificat de ce PC, quand run.py sert la liaison chiffrée
app.state.streams = {}   # flux en cours (pour le diagnostic de la fenêtre du PC)


def token_ok(token: str | None) -> bool:
    """Accès temporaire d'un téléphone associé, ou ancien jeton du lien tant qu'il reste autorisé."""
    d = app.state.devices
    return d.valid(token) or (d.legacy and auth.check(token, app.state.token))


def access_ok(token: str | None, session: str | None) -> bool:
    """En plus : empreinte vérifiée par le téléphone, ou PIN."""
    return token_ok(token) and (app.state.devices.unlocked(token) or app.state.pin.is_valid(session))


async def revoked(ws: WebSocket, token: str | None) -> None:
    """Se termine quand l'accès est retiré sur le PC : le flux en cours est alors coupé."""
    while token_ok(token):
        await asyncio.sleep(2)
    await ws.close(code=4401)


def _check_token(request: Request) -> None:
    given = request.headers.get("x-token") or request.query_params.get("token")
    if not token_ok(given):
        raise HTTPException(status_code=401, detail="Jeton invalide")


def _require_token(request: Request) -> None:
    """Jeton + session PIN (si un PIN est configuré)."""
    _check_token(request)
    if not access_ok(request.headers.get("x-token") or request.query_params.get("token"), request.headers.get("x-session")):
        raise HTTPException(status_code=401, detail="PIN requis")


def ui_version() -> str:
    """Change dès qu'un fichier de l'interface change : le téléphone recharge alors la page tout seul."""
    return str(max(p.stat().st_mtime_ns for p in STATIC.iterdir() if p.suffix in (".html", ".css", ".js")))


@app.get("/api/status")
async def api_status(request: Request):
    _check_token(request)
    return {"pin_required": app.state.pin.configured,
            "unlocked": access_ok(request.headers.get("x-token") or request.query_params.get("token"), request.headers.get("x-session")),
            "categories": categories.ORDER, "version": ui_version()}


@app.post("/api/diagnostic")
async def api_diagnostic(request: Request):
    """Rapport anonymisé à copier : mesures du téléphone en cours, moteur vidéo, état de Tailscale."""
    _require_token(request)
    body = await _body(request)
    cli = tailnet.find_cli()
    status = await asyncio.to_thread(tailnet.read_status, cli)
    host = request.client.host if request.client else ""
    tail = {"state": await asyncio.to_thread(tailnet.state, cli), "days": tailnet.key_days_left(status), "net": tailnet.netcheck_cached(cli), **tailnet.route_kind(host, status)}
    stats = body.get("stats") if isinstance(body.get("stats"), dict) else {}
    app_info = body.get("app") if isinstance(body.get("app"), dict) else {}
    text = await asyncio.to_thread(diagnostic.report, {k: str(v)[:40] for k, v in app_info.items()}, stats, tail)
    return {"text": text}


@app.post("/api/login")
async def api_login(request: Request):
    _check_token(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    session, retry = await asyncio.to_thread(app.state.pin.login, str(body.get("pin", "")))
    if session:
        return {"session": session}
    if retry:
        raise HTTPException(status_code=429, detail=f"Trop d'essais : réessaie dans {retry} s",
                            headers={"Retry-After": str(retry)})
    raise HTTPException(status_code=401, detail="PIN incorrect")


async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Demande illisible")
    return body


@app.post("/api/pair")
async def api_pair(request: Request):
    b = await _body(request)
    try:
        code = (app.state.devices.pairing or {}).get("code")
        device, proof = app.state.devices.pair(str(b.get("name", ""))[:200], str(b.get("pub", ""))[:400], b.get("bio") is True, str(b.get("mac", "")),
                                               request.client.host if request.client else "")
    except devices.PairError as e:
        raise HTTPException(status_code=403, detail=str(e))
    answer = {"id": device["id"], "pc": platform.node(), "mac": proof}
    if app.state.tls:   # empreinte du certificat, signée avec le code : personne ne peut la remplacer en route
        answer |= {"tls": app.state.tls, "tls_mac": devices.mac(code, "tls", app.state.tls)}
    return answer


@app.get("/api/tls")
async def api_tls():
    """Empreinte du certificat (publique). Sert aux téléphones déjà associés, qui ne la demandent que par Tailscale."""
    if not app.state.tls:
        raise HTTPException(status_code=404, detail="Liaison chiffrée indisponible")
    return {"sha256": app.state.tls}


@app.post("/api/device/challenge")
async def api_challenge(request: Request):
    nonce = app.state.devices.challenge(str((await _body(request)).get("id", "")))
    if nonce is None:
        raise HTTPException(status_code=404, detail="Ce téléphone n'est plus associé à ce PC.")
    return {"nonce": nonce, "version": ui_version()}


@app.post("/api/device/login")
async def api_device_login(request: Request):
    b = await _body(request)
    found = app.state.devices.login(str(b.get("id", "")), str(b.get("nonce", "")), str(b.get("sig", "")))
    if found is None:
        raise HTTPException(status_code=403, detail="Connexion refusée")
    return {"token": found[0], "unlocked": found[1] or not app.state.pin.configured}


@app.post("/api/device/logout")
async def api_device_logout(request: Request):
    app.state.devices.logout(request.headers.get("x-token"))
    return {}


@app.get("/api/windows")
async def api_windows(request: Request):
    _require_token(request)
    wins = await asyncio.to_thread(winapi.list_windows)
    apps = await asyncio.to_thread(catalog.apps)
    for w in wins:
        w["category"] = categories.categorize(w["process"])
        found = catalog.match_app(w, apps)
        w["app"] = found["name"] if found else None     # nom officiel (« Calculatrice » plutôt que « ApplicationFrameHost »)
        w["icon"] = catalog.window_icon_key(w, apps)   # logo officiel de l'application (None : la page affiche l'initiale)
        w["fitted"] = winapi.is_fitted(w["hwnd"])
        w["rotated"] = display.is_rotated()
        w["size"] = winapi.size_mode(w["hwnd"])         # format choisi (None : taille d'origine)
        w.pop("exe", None)                              # chemins du PC : inutiles au téléphone
        w.pop("aumid", None)
    return wins


@app.post("/api/windows/order")
async def api_order(request: Request):
    """Nouvel ordre d'empilement des fenêtres, de la plus proche à la plus lointaine."""
    _require_token(request)
    try:
        hwnds = [int(h) for h in (await request.json())["hwnds"]][:200]
    except (ValueError, TypeError, KeyError):
        raise HTTPException(status_code=400, detail="Ordre invalide")
    await asyncio.to_thread(winapi.set_order, hwnds)
    return {"ok": True}


@app.get("/api/apps")
async def api_apps(request: Request, refresh: bool = False):
    """Toutes les applications installées sur ce PC, avec leur logo, leur état (ouverte ou non) et les favoris."""
    _require_token(request)
    apps = await asyncio.to_thread(catalog.apps, refresh)
    wins = await asyncio.to_thread(winapi.list_windows)
    running, favs = catalog.running_names(wins, apps), {n.casefold() for n in catalog.load_favorites()}
    return [{"id": a["id"], "name": a["name"], "store": a["store"], "icon": a["icon"],
             "running": a["name"] in running, "favorite": a["name"].casefold() in favs} for a in apps]


@app.post("/api/apps/{app_id}/launch")
async def api_launch(app_id: str, request: Request):
    _require_token(request)
    try:
        name = await asyncio.to_thread(catalog.launch, app_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Application introuvable")
    return {"name": name}


@app.post("/api/apps/{app_id}/favorite")
async def api_favorite(app_id: str, request: Request):
    _require_token(request)
    found = await asyncio.to_thread(catalog.find, app_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Application introuvable")
    try:
        on = bool((await request.json()).get("on", True))
    except Exception:
        on = True
    catalog.set_favorite(found["name"], on)
    return {"name": found["name"], "favorite": on}


@app.get("/api/icons/{key}.png")
async def api_icon(key: str, request: Request):
    _require_token(request)
    source = catalog.icon_source(key)   # seules les clés données par le serveur sont servies : jamais un chemin libre
    data = await asyncio.to_thread(icons.get_icon, source) if source else None
    if data is None:
        return Response(status_code=404)
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


_thumb_slots = asyncio.Semaphore(2)   # PrintWindow peut bloquer sur une appli figée : on limite la casse


@app.get("/api/windows/{hwnd}/thumb")
async def api_thumb(hwnd: int, request: Request, big: bool = False):
    _require_token(request)
    if not winapi.window_exists(hwnd):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    try:
        async with _thumb_slots:
            data = await asyncio.wait_for(asyncio.to_thread(thumbs.thumbnail, hwnd, thumbs.WIDE if big else 560), timeout=3)
    except asyncio.TimeoutError:
        data = None
    if data is None:
        return Response(status_code=204)   # pas d'aperçu : la page affiche l'initiale colorée
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=4"})


@app.post("/api/windows/{hwnd}/close")
async def api_close(hwnd: int, request: Request):
    """Ferme une fenêtre du PC, comme un clic sur sa croix."""
    _require_token(request)
    try:
        done = await asyncio.to_thread(winapi.close_window, hwnd)
    except Exception:
        raise HTTPException(status_code=409, detail="Windows refuse : ce programme est lancé en administrateur")
    if not done:
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    return {"closing": True}


@app.post("/api/windows/{hwnd}/fit")
async def api_fit(hwnd: int, request: Request):
    """Redimensionne la fenêtre du PC à la forme de l'écran du téléphone (corps : {"w": largeur, "h": hauteur})."""
    _require_token(request)
    try:
        body = await request.json()
        aspect = float(body["w"]) / float(body["h"])
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        raise HTTPException(status_code=400, detail="Dimensions invalides")
    if not await asyncio.to_thread(winapi.fit_window, hwnd, aspect):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    return {"fitted": True}


@app.post("/api/windows/{hwnd}/size")
async def api_size(hwnd: int, request: Request):
    """Met la fenêtre du PC au format choisi (corps : {"mode": "phone"|"fit"|"screen"|"desktop", "w": ..., "h": ...}).
    « phone » pivote aussi l'écran du PC en portrait ; les autres formats le remettent à l'horizontale s'il avait pivoté."""
    _require_token(request)
    try:
        body = await request.json()
        mode = str(body["mode"])
        aspect = float(body["w"]) / float(body["h"]) if mode in ("phone", "fit") else 0.5
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        raise HTTPException(status_code=400, detail="Format invalide")
    if mode not in winapi.SIZE_MODES:
        raise HTTPException(status_code=400, detail="Format inconnu")
    if not winapi.window_exists(hwnd):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    was_rotated = display.is_rotated()
    if mode == "phone":
        await asyncio.to_thread(winapi.size_window, hwnd, "fit", aspect)   # mémorise la taille d'origine avant que l'écran ne bouge
        if not await asyncio.to_thread(display.rotate_portrait, hwnd):
            raise HTTPException(status_code=409, detail="Windows ou le pilote graphique refuse de pivoter l'écran")
        if not was_rotated:
            await asyncio.sleep(0.8)                                        # la zone utile a changé
    else:
        await asyncio.to_thread(display.restore)
    if not await asyncio.to_thread(winapi.size_window, hwnd, mode, aspect):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    return {"mode": mode, "rotated": display.is_rotated()}


@app.get("/api/perf")
async def api_perf(request: Request):
    """Processeur, mémoire, carte graphique, disques et réseau du PC, à cet instant."""
    _require_token(request)
    return await asyncio.to_thread(perf.read)


@app.get("/api/update")
async def api_update(request: Request, force: bool = False):
    """Version installée, dernière version publiée et avancement d'une installation en cours."""
    _require_token(request)
    return await asyncio.to_thread(updater.check, force)


@app.post("/api/update/install")
async def api_update_install(request: Request):
    """Télécharge la dernière version, vérifie son empreinte et l'installe en silence : Hover redémarre tout seul."""
    _require_token(request)
    try:
        await asyncio.to_thread(updater.install_in_background)
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"started": True}


@app.post("/api/update/auto")
async def api_update_auto(request: Request):
    """Active ou coupe l'installation automatique de nuit (corps : {"on": bool})."""
    _require_token(request)
    body = await request.json()
    await asyncio.to_thread(updater.save_state, auto=bool(body.get("on")))
    return {"auto": bool(body.get("on"))}


async def _unlock_call(request: Request, method: str, path: str, body=None, raw=False):
    """Passe la demande à l'aide de déverrouillage, avec les mêmes droits que le reste de Hover (téléphone associé, PIN)."""
    _require_token(request)
    try:
        return await asyncio.to_thread(unlock.call, method, path, body, raw)
    except unlock.Unavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except unlock.Refused as e:
        raise HTTPException(status_code=e.status if e.status in (404, 409) else 502, detail=str(e))


@app.get("/api/unlock")
async def api_unlock_state(request: Request):
    """Le PC est-il verrouillé, et le déverrouillage à distance est-il activé ?"""
    _require_token(request)
    return await asyncio.to_thread(unlock.state)


@app.get("/api/unlock/frame")
async def api_unlock_frame(request: Request):
    data = await _unlock_call(request, "GET", "/frame?w=960", raw=True)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/unlock/{action}")
async def api_unlock_action(action: str, request: Request):
    """action : type (texte), press (touche), click (x, y), remember (code à mémoriser), forget, now (utilise le code mémorisé)."""
    if action not in ("type", "press", "click", "remember", "forget", "now"):
        raise HTTPException(status_code=404, detail="Inconnu")
    body = await request.json() if action in ("type", "press", "click", "remember") else None
    path, payload = {"remember": ("/secret", body), "now": ("/unlock", {}), "forget": ("/forget", {})}.get(action, (f"/{action}", body))
    await _unlock_call(request, "POST", path, payload)
    return {"ok": True}


@app.get("/api/wake")
async def api_wake(request: Request):
    """Code de réveil de ce PC et liste des PC que celui-ci peut réveiller."""
    _require_token(request)
    code = await asyncio.to_thread(wake.make_code)
    return {"code": code, "targets": [{"name": t["name"]} for t in await asyncio.to_thread(wake.load)]}


@app.post("/api/wake/add")
async def api_wake_add(request: Request):
    """Enregistre un PC à réveiller (corps : {"code": "hover-reveil:…"})."""
    _require_token(request)
    try:
        target = await asyncio.to_thread(wake.add, str((await request.json()).get("code", "")))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"name": target["name"]}


@app.post("/api/wake/remove")
async def api_wake_remove(request: Request):
    _require_token(request)
    await asyncio.to_thread(wake.remove, str((await request.json()).get("name", "")))
    return {"ok": True}


@app.post("/api/wake/send")
async def api_wake_send(request: Request):
    """Envoie le signal de réveil à un PC enregistré (corps : {"name": "…"})."""
    _require_token(request)
    try:
        sent = await asyncio.to_thread(wake.wake, str((await request.json()).get("name", "")))
    except KeyError:
        raise HTTPException(status_code=404, detail="PC inconnu")
    return {"sent": sent}


@app.get("/api/levels")
async def api_levels(request: Request):
    """Volume et luminosité actuels du PC."""
    _require_token(request)
    return await asyncio.to_thread(pclevels.read)


@app.post("/api/levels")
async def api_set_levels(request: Request):
    """Règle le volume, la coupure du son ou la luminosité (corps : {"volume": 0..100, "muted": bool, "brightness": 0..100})."""
    _require_token(request)
    try:
        body = await request.json()
        changes = {k: body[k] for k in ("volume", "muted", "brightness", "app", "app_volume", "app_muted") if k in body}
        return await asyncio.to_thread(pclevels.apply, changes)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=400, detail="Réglage invalide")


@app.post("/api/display/rotate")
async def api_rotate(request: Request):
    """Met en portrait l'écran du PC qui porte la fenêtre (corps : {"hwnd": ...}), pour les fenêtres trop larges pour le téléphone."""
    _require_token(request)
    try:
        hwnd = int((await request.json())["hwnd"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Fenêtre manquante")
    if not winapi.window_exists(hwnd):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    if not await asyncio.to_thread(display.rotate_portrait, hwnd):
        raise HTTPException(status_code=409, detail="Windows ou le pilote graphique refuse de pivoter l'écran")
    return {"rotated": True}


@app.post("/api/windows/{hwnd}/restore")
async def api_restore(hwnd: int, request: Request, keep_display: bool = False):
    """Remet l'écran à l'horizontale s'il avait pivoté (sauf keep_display : on passe à une autre fenêtre), puis la fenêtre à sa taille et sa place d'origine."""
    _require_token(request)
    if not keep_display:
        await asyncio.to_thread(display.restore)
    await asyncio.to_thread(winapi.restore_window, hwnd)
    return {"fitted": False, "rotated": False}


@app.post("/api/windows/{hwnd}/focus")
async def api_focus(hwnd: int, request: Request):
    _require_token(request)
    if not winapi.window_exists(hwnd):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    ok = await asyncio.to_thread(winapi.focus_window, hwnd)
    return {"focused": ok}


class PadPath:
    """Chemin total du doigt sur le pavé, compté par le téléphone (X, Y) avec un numéro d'ordre (k). Ces messages arrivent par deux voies
    (UDP, rapide mais avec pertes ; WebSocket, fiable) : le total permet d'oublier les doublons et de rattraper ce qui s'est perdu."""

    def __init__(self):
        self.k, self.x, self.y = 0, 0.0, 0.0

    def step(self, msg: dict) -> tuple[float, float]:
        k, x, y = int(msg["k"]), float(msg["X"]), float(msg["Y"])
        if k <= self.k or not (math.isfinite(x) and math.isfinite(y)):
            return 0.0, 0.0
        dx, dy = x - self.x, y - self.y
        self.k, self.x, self.y = k, x, y
        return dx, dy


async def _run_inputs(q: asyncio.Queue, hwnd: int, path: PadPath) -> None:
    """Exécute les commandes une par une, dans l'ordre, sans jamais retenir les accusés de réception ni les images."""
    while True:
        msg = await q.get()
        try:
            if "k" in msg:
                while msg.get("t") == "rmove" and not q.empty() and q._queue[0].get("t") == "rmove" and "k" in q._queue[0]:
                    nxt = q.get_nowait()                       # plusieurs déplacements en attente : le plus récent contient les autres
                    msg = nxt if int(nxt["k"]) > int(msg["k"]) else msg
                dx, dy = path.step(msg)
                if msg["t"] != "rmove" and (dx or dy):         # un clic arrive avant le dernier déplacement (perdu) : on l'applique d'abord
                    await asyncio.to_thread(_handle_input, {"t": "rmove", "dx": dx, "dy": dy}, hwnd)
                msg = {**msg, "dx": dx, "dy": dy}
                if msg["t"] == "rmove" and not (dx or dy):
                    continue
            await asyncio.to_thread(_handle_input, msg, hwnd)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue  # message mal formé : ignoré
        except Exception:
            log.exception("[commandes] action impossible")     # une action refusée par Windows ne doit pas couper les suivantes


def _handle_input(msg: dict, hwnd: int) -> None:
    """Exécute un message d'entrée du téléphone. Les coordonnées x, y sont normalisées (0..1)."""
    t = msg.get("t")
    if t in ("click", "down", "up", "move", "scroll"):
        rect = winapi.get_rect(hwnd)
        if rect is None:
            return
        if not winapi.is_foreground(hwnd):
            winapi.focus_window(hwnd)
        x, y = inputs.map_point(float(msg.get("x", 0.5)), float(msg.get("y", 0.5)), rect)
        button = msg.get("button", "left")
        if t == "click":
            inputs.click(x, y, button, int(msg.get("count", 1)))
        elif t == "down":
            inputs.button_down(x, y, button)
        elif t == "up":
            inputs.button_up(x, y, button)
        elif t == "move":
            inputs.move_to(x, y)
        else:
            inputs.scroll(x, y, float(msg.get("notches", 0)))
    elif t in ("rmove", "cclick", "cdown", "cup", "cscroll"):
        # Mode Trackpad : déplacement relatif, clics et molette à la position du curseur
        rect = winapi.get_rect(hwnd)
        if rect is None:
            return
        if not winapi.is_foreground(hwnd):
            winapi.focus_window(hwnd)
        button = msg.get("button", "left")
        if t == "rmove":
            dx = min(max(float(msg.get("dx", 0)), -3000), 3000)
            dy = min(max(float(msg.get("dy", 0)), -3000), 3000)
            inputs.move_relative(dx, dy, rect)
            return
        x, y = inputs.cursor_in(rect)
        if t == "cclick":
            inputs.click(x, y, button, int(msg.get("count", 1)))
        elif t == "cdown":
            inputs.button_down(x, y, button)
        elif t == "cup":
            inputs.button_up(x, y, button)
        else:
            inputs.scroll(x, y, float(msg.get("notches", 0)))
    elif t == "key":
        if not winapi.is_foreground(hwnd):
            winapi.focus_window(hwnd)
        inputs.hotkey([str(k) for k in msg.get("keys", [])])
    elif t == "text":
        if not winapi.is_foreground(hwnd):
            winapi.focus_window(hwnd)
        inputs.type_text(str(msg.get("text", ""))[:2000])


UDP_DEAD = 5.0                                                 # secondes sans réponse avant de renoncer à l'UDP
PROTOCOL = 3                                                   # version du dialogue PC / téléphone
FEATURES = ["stats", "cursor_shape", "win_size", "state", "ts", "pad_udp", "fec", "fast", "beat"]       # ce que ce serveur sait faire ; le téléphone annonce les siennes à son tour


@app.websocket("/ws/{hwnd}")
async def ws_stream(ws: WebSocket, hwnd: int,
                    token: str | None = Query(None),
                    session: str | None = Query(None),
                    max_width: int = Query(1600, ge=240, le=3840),
                    quality: int = Query(85, ge=20, le=95),
                    fps: int = Query(120, ge=5, le=240),
                    v: int = Query(1, ge=1, le=2),          # 2 : images numérotées, avec accusés de réception
                    h264: bool = Query(False),              # le téléphone sait lire la vidéo
                    regul: str = Query("auto"),
                    av1: bool = Query(False),
                    hevc: bool = Query(False),
                    lost: float = Query(0, ge=0, le=3_600_000),   # reconnexion : durée sans image (ms)
                    ts: bool = Query(False)):              # le téléphone sait lire l'AV1 et l'utilisateur le souhaite (expérimental)
    if not access_ok(token, session):
        await ws.close(code=4401)
        return
    if not winapi.window_exists(hwnd):
        await ws.close(code=4404)
        return
    await ws.accept()
    loop, out = asyncio.get_running_loop(), asyncio.Queue()
    send_lock = asyncio.Lock()  # plusieurs tâches écrivent sur le même WebSocket

    def emit(item):   # appelé par le fil du flux
        try:
            loop.call_soon_threadsafe(out.put_nowait, item)
        except RuntimeError:
            pass      # serveur en train de s'arrêter

    stream = video.Stream(hwnd, emit, max_width, quality, fps, v2=v == 2, video=h264, profile=regul, av1=av1, ts=ts, hevc=hevc)
    if stream.regulator.level:
        stream.apply_level(stream.regulator.level, "profil économie")
    client = {"protocol": 1, "features": set()}   # un ancien téléphone n'annonce rien : on ne lui envoie que l'essentiel
    app.state.streams[id(stream)] = stream
    journal, phone = app.state.suivi, {}
    seance = journal.open(hwnd, "Bureau du PC" if hwnd == 0 else await asyncio.to_thread(winapi.process_name, hwnd), lost)
    ordre = seance["ordre"]

    async def send_json(data: dict):
        async with send_lock:
            await ws.send_json(data)

    todo: asyncio.Queue = asyncio.Queue()   # commandes à exécuter

    seen, seen_order = set(), collections.deque()   # demandes déjà traitées : elles arrivent par les deux liaisons

    def answer(msg: dict) -> None:
        """Accusé, image à renvoyer, image complète demandée."""
        if msg["t"] == "ack":
            stream.ack(msg.get("n", 0))
            return
        if (k := msg.get("k")) is not None:
            if k in seen:
                return
            seen.add(k); seen_order.append(k)
            if len(seen_order) > 500:
                seen.discard(seen_order.popleft())
        if msg["t"] == "keyframe":     # le décodeur du téléphone a perdu le fil
            stream.key()
        else:                          # images perdues en UDP : renvoyées par la voie fiable
            for n in [int(x) for x in list(msg.get("n", []))[:24]]:
                if n in sent_log:
                    out.put_nowait(("resend", sent_log[n]))

    def from_udp(raw):   # déplacement du pointeur arrivé par UDP
        try:
            msg = json.loads(raw)
            if msg.get("t") == "rmove" and "k" in msg:
                todo.put_nowait(msg)
            elif msg.get("t") in ("ack", "nack", "keyframe"):
                answer(msg)
            elif msg.get("t") == "beat":
                rtc_link.heard(int(msg["n"]), bool(msg.get("z")))
        except (ValueError, TypeError, AttributeError, KeyError):
            pass

    rtc_link = rtc.RtcLink(from_udp)
    stream.lossy = lambda: rtc_link.is_open
    stream.health = rtc_link.health
    sent_log = {}   # dernières images envoyées (numéro → octets) : le téléphone peut en redemander une perdue en UDP
    ordered = {"barrier": 0}   # numéro de la dernière image passée par le WebSocket : tant que le téléphone ne l'a pas accusée, les suivantes y passent aussi (ordre conservé)

    async def sender():
        await send_json({"type": "hello", "protocol": PROTOCOL, "features": FEATURES + (["udp"] if rtc.available() else [])})
        stream.start()
        while (item := await out.get()) is not None:
            if isinstance(item, dict):
                await send_json(item)
                continue
            if isinstance(item, tuple):          # image redemandée : renvoyée par la liaison fiable
                if stream.stuck(UDP_DEAD) or not rtc_link.send_big(item[1]):
                    async with send_lock:
                        await ws.send_bytes(item[1])
                continue
            if v == 2:
                sent_log[struct.unpack(">I", item[1:5])[0]] = item
                if len(sent_log) > 400:
                    del sent_log[next(iter(sent_log))]
            rescue = stream.stuck(UDP_DEAD)        # UDP muet depuis longtemps : on repasse par le WebSocket (pas avant : après une coupure, il repart bien plus tard que l'UDP)
            if v == 2 and not rescue and item[0] != video.JPEG and stream.acked >= ordered["barrier"] and rtc_link.send(item):
                continue                       # image vidéo légère : partie par UDP
            if v == 2:
                n = struct.unpack(">I", item[1:5])[0]
                if not rescue and rtc_link.send_big(item):
                    if item[0] == video.JPEG or len(item) > rtc.MAX_UDP:   # une image légère ne retient pas les suivantes : sinon, liaison rouverte en pleine vidéo, on ne quitterait plus cette voie
                        ordered["barrier"] = n
                    continue
                ordered["barrier"] = n
            async with send_lock:
                await ws.send_bytes(item)
            if v == 1:
                stream.ack(stream.seq)   # ancien protocole : pas d'accusé, l'envoi en tient lieu

    nego = {"task": None}

    def negotiate(sdp):   # à part : pendant ce temps, les accusés continuent d'être lus et l'image ne s'arrête pas
        before = nego["task"]

        async def run():
            if before:
                await asyncio.wait([before])
            if sdp is None:
                await rtc_link.close()
                return
            try:
                reply = {"type": "rtc", "sdp": await asyncio.wait_for(rtc_link.answer(sdp), 8)}
            except Exception as e:
                log.info("[udp] liaison impossible (%s)", e)
                reply = {"type": "rtc", "error": True}
            try:
                await send_json(reply)
            except (WebSocketDisconnect, RuntimeError):   # téléphone parti entre-temps
                pass
        nego["task"] = asyncio.create_task(run())

    async def receiver():
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
                if msg.get("t") in ("ack", "nack", "keyframe"):
                    answer(msg)
                elif msg.get("t") == "ping":   # le téléphone vérifie que la liaison est vivante (et cale son horloge sur celle du PC)
                    await send_json({"type": "pong", "c": msg.get("c"), "s": telemetry.now_ms()})
                elif msg.get("t") == "hello":   # négociation : version du dialogue et fonctions comprises par le téléphone
                    client["protocol"] = int(msg.get("protocol", 1))
                    client["features"] = {str(f)[:30] for f in list(msg.get("features", []))[:20]}
                    rtc_link.shards = "fec" in client["features"]
                elif msg.get("t") == "clock":
                    stream.telemetry.clock.update(msg["off"], msg["rtt"])
                elif msg.get("t") == "m":      # images affichées : réception, décodage, affichage
                    stream.telemetry.frames_shown(msg["f"][:300])
                elif msg.get("t") == "phone":      # état du téléphone, toutes les 2 s : type de réseau, trous de son
                    seance["lecteur"] = str(msg.get("lect") or "")[:80]
                    phone.update(net=str(msg.get("net") or "")[:12], trous=int(msg.get("trous") or 0), muet=min(3_600_000, int(msg.get("muet") or 0)))
                    journal.ways(seance, [(float(a), min(600_000, int(b)), int(c)) for a, b, c in list(msg.get("bas", []))[:50]], "bas")
                elif msg.get("t") == "pertes":     # morceaux reçus, perdus, images réparées ; silences du réseau [durée ms, morceaux perdus pendant ce temps]
                    got, gone, fixed = (max(0, min(100_000, int(msg.get(k) or 0))) for k in ("recus", "perdus", "repares"))
                    rtc_link.losses(got, gone)
                    journal.losses(seance, got, gone, fixed, [(int(a), int(b)) for a, b in list(msg.get("pauses", []))[:20]])
                elif msg.get("t") == "rtc" and msg.get("stop"):   # le téléphone abandonne l'UDP : tout repasse par le WebSocket
                    if msg.get("why"):
                        why = " ".join(str(msg["why"])[:120].split())
                        log.info("[udp] abandonnée par le téléphone : %s | %s", why, rtc_link.health())
                        journal.link(seance, why)
                    negotiate(None)
                elif msg.get("t") == "rtc" and rtc.available() and isinstance(msg.get("sdp"), str):   # le téléphone propose une liaison UDP
                    negotiate(msg["sdp"])
                elif msg.get("t") == "view":       # largeur réelle d'affichage (en pixels de l'écran du téléphone) : l'image est préparée à cette taille, sans ré-échantillonnage flou
                    stream.set_view(int(msg["w"]))
                else:
                    todo.put_nowait(msg)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue  # message mal formé : ignoré

    async def watch_input():
        """Dit au téléphone quand un champ de saisie est actif dans la fenêtre (le clavier s'ouvre alors tout seul)."""
        last = False   # état de départ : pas de champ actif, rien à annoncer
        while True:
            on = bool(winapi.is_foreground(hwnd) and await asyncio.to_thread(uia.focused_editable))
            if on != last:
                last = on
                await send_json({"type": "input", "on": on})
            await asyncio.sleep(0.35)

    async def stats():
        """Une fois par seconde : les mesures du flux, pour le tableau de supervision du téléphone."""
        host, was_open = ws.client.host if ws.client else "", False
        while True:
            await asyncio.sleep(1)
            for ms, cause in stream.telemetry.take_freezes():
                journal.event(seance, ms, cause)
            journal.ways(seance, rtc_link.take_gaps(), "haut")
            if "stats" not in client["features"]:
                continue
            route = tailnet.route_kind(host, await asyncio.to_thread(tailnet.read_status, tailnet.find_cli()) if host.startswith("100.") else None)
            journal.big(seance, stream.take_trips())
            if rtc_link.is_open != was_open:
                was_open = rtc_link.is_open
                journal.link(seance, "ouverte" if was_open else "fermée")
            journal.tick(seance, {**stream.telemetry.snapshot(), "level": stream.regulator.level}, route["kind"], rtc_link.is_open, phone)
            if text := journal.dump():
                await asyncio.to_thread(journal.write, text)
            await send_json({"type": "stats", **stream.telemetry.snapshot(), **stream.info(), "route": route, "udp": rtc_link.info()})

    async def beat():
        while True:
            await asyncio.sleep(rtc.BEAT)
            if "beat" in client["features"]:
                rtc_link.beat()

    tasks = [asyncio.create_task(beat()), asyncio.create_task(sender()), asyncio.create_task(receiver()), asyncio.create_task(_run_inputs(todo, hwnd, PadPath())), asyncio.create_task(watch_input()),
             asyncio.create_task(revoked(ws, token)), asyncio.create_task(stats())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        app.state.streams.pop(id(stream), None)
        for ms, cause in stream.telemetry.take_freezes():
            journal.event(seance, ms, cause)
        journal.close(seance, ordre)
        if seance.get("sens"):
            log.info("[sens] blocages [heure, ms, battements perdus, sens] : %s", [[time.strftime("%H:%M:%S", time.localtime(t)), *x] for t, *x in seance["sens"][-80:]])
        if seance.get("paquets"):
            log.info("[pertes] %s | silences du réseau [heure, ms, morceaux perdus] : %s", seance["paquets"], [[time.strftime("%H:%M:%S", time.localtime(t)), ms, n] for t, ms, n in seance.get("silences", [])[-60:]])
        if text := journal.dump():
            journal.write(text)
        stream.close()
        for t in tasks + ([nego["task"]] if nego["task"] else []):
            t.cancel()
        await rtc_link.close()
        try:
            await ws.close()
        except Exception:
            pass


@app.websocket("/wsaudio")
async def ws_audio(ws: WebSocket, token: str | None = Query(None), session: str | None = Query(None), opus: bool = Query(False)):
    """Son du PC (PCM 16 bits) pour le téléphone. Le son du PC est coupé tant que le téléphone écoute."""
    if not access_ok(token, session):
        await ws.close(code=4401)
        return
    await ws.accept()
    q: asyncio.Queue = asyncio.Queue(maxsize=20)   # 0,2 s au plus : au-delà, on jette le plus ancien
    try:
        fmt = await asyncio.to_thread(audio.BUS.subscribe, asyncio.get_running_loop(), q, opus)
    except Exception:
        await ws.close(code=4500)   # aucune carte son capturable
        return

    link, numbered = rtc.RtcLink(), audio.Numbered()   # liaison à part : le son n'attend pas derrière les grosses images

    async def pump():
        await ws.send_json({**fmt, "udp": rtc.available() and fmt.get("codec") == "opus"})
        while True:
            data = await q.get()
            if not link.is_open or not link.send_sound(numbered.pack(data, link.idle and all(s.regulator.level == 0 for s in app.state.streams.values()))):
                await ws.send_bytes(data)

    async def watch():   # détecte le départ du téléphone, et lui confirme que la liaison est vivante
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
                sdp = msg.get("sdp") if msg.get("t") == "rtc" else None
                if msg.get("t") == "rtc" and msg.get("stop"):
                    log.info("[son] liaison rapide abandonnée par le téléphone : %s", " ".join(str(msg.get("why") or "")[:120].split()))
                    await link.close()
            except (ValueError, AttributeError):
                sdp = None
            if isinstance(sdp, str) and rtc.available():
                try:
                    await ws.send_json({"type": "rtc", "sdp": await asyncio.wait_for(link.answer(sdp), 8)})
                except (WebSocketDisconnect, RuntimeError):
                    raise
                except Exception as e:
                    log.info("[son] liaison UDP impossible (%s)", e)
                continue
            await ws.send_json({"type": "pong"})

    tasks = [asyncio.create_task(pump()), asyncio.create_task(watch()), asyncio.create_task(revoked(ws, token))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        audio.BUS.unsubscribe(q)   # synchrone : ne doit jamais être interrompu, sinon le PC resterait muet
        await link.close()
        try:
            await ws.close()
        except Exception:
            pass


app.include_router(browser_routes.make_router(
    require_token=_require_token,
    ws_allowed=access_ok,
    get_manager=lambda: app.state.browser))
async def pc_diagnostic() -> str:
    """Diagnostic demandé depuis la fenêtre du PC : on prend le flux le plus récent, s'il y en a un."""
    cli = tailnet.find_cli()
    status = await asyncio.to_thread(tailnet.read_status, cli)
    stream = next(reversed(app.state.streams.values()), None)
    stats = {**stream.telemetry.snapshot(), **stream.info()} if stream else {}
    tail = {"state": await asyncio.to_thread(tailnet.state, cli), "days": tailnet.key_days_left(status), "kind": "local", "net": tailnet.netcheck_cached(cli)}
    report = await asyncio.to_thread(diagnostic.report, {}, stats, tail)
    return "\n\n".join(x for x in (report, app.state.suivi.text()) if x)


app.include_router(pc_routes.make_router(lambda: app.state.devices, pc_diagnostic, lambda: app.state.suivi, lambda: app.state.tls))


@app.get("/")
async def index():
    # no-cache : le navigateur revalide à chaque ouverture (rapide grâce à l'ETag) et ne garde jamais une ancienne version
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


APK = Path(__file__).resolve().parent.parent / "android" / "build" / "Hover.apk"


@app.get("/app.apk", include_in_schema=False)
async def download_apk():
    """Application Android de Hover. Ouverte à tous sur le réseau : elle ne contient aucun secret."""
    if not APK.exists():
        raise HTTPException(status_code=404, detail="APK non compilé : python android/build.py")
    return FileResponse(APK, media_type="application/vnd.android.package-archive", filename="Hover.apk")


@app.get("/sw.js", include_in_schema=False)
async def service_worker():
    """Servi à la racine pour couvrir tout le site (installation comme application)."""
    return FileResponse(STATIC / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})


class _Static(StaticFiles):
    """Revalidation à chaque ouverture (ETag) : après une mise à jour, le téléphone ne garde pas un ancien style."""

    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/static", _Static(directory=STATIC), name="static")
