"""Routes HTTP et WebSocket du navigateur mobile."""
import asyncio
import json

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from . import browser


def make_router(require_token, ws_allowed, get_manager) -> APIRouter:
    r = APIRouter()

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def fail(e: Exception):
        if isinstance(e, ValueError):
            raise HTTPException(status_code=400, detail=str(e))
        if isinstance(e, browser.BrowserError):
            raise HTTPException(status_code=409, detail=str(e))
        raise HTTPException(status_code=503, detail="Navigateur indisponible : " + str(e)[:120])

    @r.get("/api/browser/shortcuts")
    async def shortcuts(request: Request):
        require_token(request)
        return browser.load_shortcuts()

    @r.get("/api/browser/tabs")
    async def tabs(request: Request):
        require_token(request)
        return await get_manager().list_tabs()

    @r.post("/api/browser/tabs")
    async def open_tab(request: Request):
        require_token(request)
        data = await body(request)
        try:
            view = None
            if data.get("w") and data.get("h"):
                view = (min(max(float(data["w"]), 100), 4000), min(max(float(data["h"]), 100), 8000))
            tab = await get_manager().open_tab(str(data.get("url", "")), bool(data.get("mobile", True)), view)
            return await get_manager().info(tab)
        except Exception as e:
            fail(e)

    @r.delete("/api/browser/tabs/{tab_id}")
    async def close_tab(tab_id: int, request: Request):
        require_token(request)
        try:
            await get_manager().close_tab(tab_id)
        except Exception as e:
            fail(e)
        return {"closed": True}

    @r.post("/api/browser/tabs/{tab_id}/go")
    async def go(tab_id: int, request: Request):
        require_token(request)
        try:
            await get_manager().navigate(tab_id, str((await body(request)).get("url", "")))
        except Exception as e:
            fail(e)
        return {"ok": True}

    @r.post("/api/browser/tabs/{tab_id}/nav")
    async def nav(tab_id: int, request: Request):
        require_token(request)
        try:
            await get_manager().nav(tab_id, str((await body(request)).get("action", "")))
        except Exception as e:
            fail(e)
        return {"ok": True}

    @r.get("/api/browser/tabs/{tab_id}/thumb")
    async def thumb(tab_id: int, request: Request):
        require_token(request)
        try:
            data = await get_manager().thumbnail(tab_id)
        except Exception:
            return Response(status_code=204)
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=4"})

    @r.websocket("/ws/browser/{tab_id}")
    async def ws_browser(ws: WebSocket, tab_id: int, token: str | None = Query(None),
                         session: str | None = Query(None), quality: int = Query(65, ge=20, le=95)):
        if not ws_allowed(token, session):
            await ws.close(code=4401)
            return
        mgr = get_manager()
        tab = mgr.tabs.get(tab_id)
        if tab is None:
            await ws.close(code=4404)
            return
        await ws.accept()
        lock, last = asyncio.Lock(), {"size": None, "info": None}

        async def send_json(d):
            async with lock:
                await ws.send_json(d)

        async def on_frame(data: bytes):
            # géométrie fixe = définition nette de l'écran émulé ; les images rapides (plus petites) sont étirées côté client
            k = 2 if tab.mobile else 1
            size = (tab.size["width"] * k, tab.size["height"] * k)
            async with lock:
                try:
                    if size != last["size"]:
                        last["size"] = size
                        await ws.send_json({"type": "geometry", "width": size[0], "height": size[1]})
                    await ws.send_bytes(data)
                except Exception:
                    pass   # client parti

        async def watch_info():
            while True:   # titre et adresse courants (barre d'adresse de la page)
                if tab.id not in mgr.tabs:
                    await send_json({"type": "closed"})
                    return
                info = await mgr.info(tab)
                key = (info["title"], info["url"])
                if key != last["info"]:
                    last["info"] = key
                    await send_json({"type": "info", "title": info["title"], "url": info["url"]})
                await asyncio.sleep(1)

        async def watch_input(state={"on": None}):
            # le clavier du téléphone s'ouvre quand le focus entre dans un champ de saisie, et se ferme quand il en sort
            while True:
                if tab.id not in mgr.tabs:
                    return
                on = await mgr.editable_focused(tab)
                if on != state["on"]:
                    state["on"] = on
                    await send_json({"type": "input", "on": on})
                await asyncio.sleep(0.3)

        stop = await mgr.screencast(tab, on_frame, quality)
        watcher = asyncio.create_task(watch_info())
        watcher2 = asyncio.create_task(watch_input())
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    await mgr.handle_input(tab, json.loads(raw))
                except (ValueError, TypeError):
                    continue
                except Exception:
                    if tab.id not in mgr.tabs:
                        break
        except WebSocketDisconnect:
            pass
        finally:
            watcher.cancel()
            watcher2.cancel()
            await stop()
            try:
                await ws.close()
            except Exception:
                pass

    return r
