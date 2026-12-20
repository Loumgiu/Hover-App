"""Serveur FastAPI : liste des fenêtres, focus, flux d'images et entrées par WebSocket."""
import asyncio
import contextlib
import json
import platform
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import audio, auth, browser, browser_routes, capture, catalog, categories, devices, display, icons, inputs, pc_routes, pin, thumbs, uia, video, winapi

STATIC = Path(__file__).resolve().parent.parent / "static"

@contextlib.asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(display.restore)   # écran resté pivoté après un arrêt brutal : on le remet comme avant
    await asyncio.to_thread(audio.restore_pc)   # son du PC resté coupé après un arrêt brutal : on le remet
    display.start_emergency_hotkey()
    yield
    await asyncio.to_thread(display.restore)
    await asyncio.to_thread(audio.BUS.shutdown)
    await _app.state.browser.shutdown()   # ferme proprement Edge à l'arrêt du serveur


app = FastAPI(title="Hover", lifespan=lifespan)
app.state.browser = browser.BrowserManager()
app.state.token = auth.load_token()
app.state.pin = pin.PinGate()
app.state.devices = devices.Devices()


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
        device, proof = app.state.devices.pair(str(b.get("name", ""))[:200], str(b.get("pub", ""))[:400], b.get("bio") is True, str(b.get("mac", "")))
    except devices.PairError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"id": device["id"], "pc": platform.node(), "mac": proof}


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
async def api_thumb(hwnd: int, request: Request):
    _require_token(request)
    if not winapi.window_exists(hwnd):
        raise HTTPException(status_code=404, detail="Fenêtre introuvable")
    try:
        async with _thumb_slots:
            data = await asyncio.wait_for(asyncio.to_thread(thumbs.thumbnail, hwnd), timeout=3)
    except asyncio.TimeoutError:
        data = None
    if data is None:
        return Response(status_code=204)   # pas d'aperçu : la page affiche l'initiale colorée
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=4"})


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


@app.websocket("/ws/{hwnd}")
async def ws_stream(ws: WebSocket, hwnd: int,
                    token: str | None = Query(None),
                    session: str | None = Query(None),
                    max_width: int = Query(1600, ge=240, le=3840),
                    quality: int = Query(85, ge=20, le=95),
                    fps: int = Query(120, ge=5, le=240),
                    v: int = Query(1, ge=1, le=2),          # 2 : images numérotées, avec accusés de réception
                    h264: bool = Query(False)):             # le téléphone sait lire la vidéo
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

    stream = video.Stream(hwnd, emit, max_width, quality, fps, v2=v == 2, video=h264)

    async def send_json(data: dict):
        async with send_lock:
            await ws.send_json(data)

    async def sender():
        stream.start()
        while (item := await out.get()) is not None:
            if isinstance(item, dict):
                await send_json(item)
                continue
            async with send_lock:
                await ws.send_bytes(item)
            if v == 1:
                stream.ack(stream.seq)   # ancien protocole : pas d'accusé, l'envoi en tient lieu

    async def receiver():
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
                if msg.get("t") == "ack":
                    stream.ack(msg.get("n", 0))
                elif msg.get("t") == "ping":   # le téléphone vérifie que la liaison est vivante
                    await send_json({"type": "pong"})
                elif msg.get("t") == "keyframe":   # le décodeur du téléphone a perdu le fil
                    stream.key()
                else:
                    await asyncio.to_thread(_handle_input, msg, hwnd)
            except (ValueError, TypeError):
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

    tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver()), asyncio.create_task(watch_input()),
             asyncio.create_task(revoked(ws, token))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        stream.close()
        for t in tasks:
            t.cancel()
        try:
            await ws.close()
        except Exception:
            pass


@app.websocket("/wsaudio")
async def ws_audio(ws: WebSocket, token: str | None = Query(None), session: str | None = Query(None)):
    """Son du PC (PCM 16 bits) pour le téléphone. Le son du PC est coupé tant que le téléphone écoute."""
    if not access_ok(token, session):
        await ws.close(code=4401)
        return
    await ws.accept()
    q: asyncio.Queue = asyncio.Queue(maxsize=40)
    try:
        fmt = await asyncio.to_thread(audio.BUS.subscribe, asyncio.get_running_loop(), q)
    except Exception:
        await ws.close(code=4500)   # aucune carte son capturable
        return

    async def pump():
        await ws.send_json(fmt)
        while True:
            await ws.send_bytes(await q.get())

    async def watch():   # détecte le départ du téléphone, et lui confirme que la liaison est vivante
        while True:
            await ws.receive_text()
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
        try:
            await ws.close()
        except Exception:
            pass


app.include_router(browser_routes.make_router(
    require_token=_require_token,
    ws_allowed=access_ok,
    get_manager=lambda: app.state.browser))
app.include_router(pc_routes.make_router(lambda: app.state.devices))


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
