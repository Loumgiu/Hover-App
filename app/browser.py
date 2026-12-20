"""Navigateur mobile : Edge en arrière-plan (sans fenêtre), piloté par Playwright, profil persistant.
Chaque onglet a son émulation (téléphone ou ordinateur) ; les sessions (cookies) sont partagées."""
import asyncio
import base64
import io
import itertools
import json
import re
import shutil
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from PIL import Image

PROFILE_DIR = Path(__file__).resolve().parent.parent / ".browser_profile"
SHORTCUTS_FILE = Path(__file__).resolve().parent.parent / "shortcuts.json"
SETTLE = 0.2   # secondes sans changement avant la capture nette
BURST_FRAMES, BURST_WINDOW = 4, 0.25   # 4 images en 0,25 s (~16/s) = défilement ou vidéo
MAX_TABS = 6
PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1100, "height": 760}
SEARCH_URL = "https://duckduckgo.com/?q="

DEFAULT_SHORTCUTS = [
    {"name": "Navigateur", "url": "https://duckduckgo.com", "mobile": True},
    {"name": "Discord", "url": "https://discord.com/app", "mobile": True},
    {"name": "YouTube", "url": "https://m.youtube.com", "mobile": True},
    {"name": "GitHub", "url": "https://github.com", "mobile": True},
    {"name": "WhatsApp Web", "url": "https://web.whatsapp.com", "mobile": False},
]

_KEYS = {"enter": "Enter", "escape": "Escape", "tab": "Tab", "backspace": "Backspace", "delete": "Delete",
         "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight", "home": "Home",
         "end": "End", "pageup": "PageUp", "pagedown": "PageDown", "space": "Space", "ctrl": "Control",
         "alt": "Alt", "shift": "Shift", "win": "Meta"}


class BrowserError(RuntimeError):
    pass


_FORBIDDEN = re.compile(r"^(javascript|data|file|about|blob|view-source|vbscript|chrome|edge|ftp|ws|wss):", re.I)


def normalize_url(raw: str) -> str:
    """Adresse saisie -> URL http(s). Un texte sans point ni schéma devient une recherche.
    Tout autre schéma (file:, javascript:, data:...) est refusé."""
    raw = (raw or "").strip()
    if not raw or len(raw) > 2048:
        raise ValueError("Adresse vide ou trop longue.")
    if re.match(r"^https?://", raw, re.I):
        return raw
    if _FORBIDDEN.match(raw) or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raise ValueError("Adresse non autorisée : seules http:// et https:// sont acceptées.")
    if re.match(r"^(localhost|\d{1,3}(\.\d{1,3}){3})(:\d+)?(/|$)", raw, re.I):
        return "http://" + raw
    if " " in raw or "." not in raw:
        return SEARCH_URL + quote_plus(raw)
    return "https://" + raw


def playwright_key(keys: list[str]) -> str | None:
    """['ctrl','c'] -> 'Control+c' ; None si une touche est inconnue."""
    out = []
    for k in keys:
        k = str(k).lower()
        if k in _KEYS:
            out.append(_KEYS[k])
        elif len(k) == 1:
            out.append(k)
        elif re.fullmatch(r"f([1-9]|1[0-2])", k):
            out.append(k.upper())
        else:
            return None
    return "+".join(out) if out else None


def load_shortcuts() -> list[dict]:
    """Raccourcis de l'accueil : shortcuts.json s'il existe et est valide, sinon ceux par défaut."""
    try:
        data = json.loads(SHORTCUTS_FILE.read_text(encoding="utf-8"))
        out = []
        for s in data:
            out.append({"name": str(s["name"])[:30], "url": normalize_url(s["url"]), "mobile": bool(s.get("mobile", True))})
        return out or DEFAULT_SHORTCUTS
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_SHORTCUTS


# Caches d'Edge, supprimés à chaque démarrage : de simples copies de pages, recréées au besoin.
# Les cookies, les connexions et le stockage des sites (Local Storage, IndexedDB) ne sont PAS touchés.
_CACHE_DIRS = ["GrShaderCache", "ShaderCache", "GraphiteDawnCache",
               "Default/Cache", "Default/Code Cache", "Default/GPUCache", "Default/DawnCache",
               "Default/DawnGraphiteCache", "Default/DawnWebGPUCache", "Default/Media Cache",
               "Default/Service Worker/CacheStorage", "Default/Service Worker/ScriptCache"]
# Edge ignore --disk-cache-size dans ce mode (mesuré : 186 Mo de cache pour 180 Mo téléchargés).
# Garantie réelle : Edge s'arrête IDLE_SECONDS après la fermeture du dernier onglet, et son cache est supprimé.
IDLE_SECONDS = 120


def purge_caches(profile: Path) -> int:
    """Supprime les caches du profil ; renvoie le nombre d'octets libérés."""
    freed = 0
    for rel in _CACHE_DIRS:
        d = profile / rel
        if d.is_dir():
            freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d, ignore_errors=True)
    return freed


def fit_size(mobile: bool, width: float, height: float) -> dict:
    """Taille de page émulée : largeur d'un téléphone (ou d'un ordinateur), hauteur à la forme de l'écran réel."""
    base = PHONE if mobile else DESKTOP
    ratio = min(max(float(height) / max(float(width), 1), 0.5), 3.0)
    return {"width": base["width"], "height": round(base["width"] * ratio)}


def find_edge() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge")


@dataclass
class Tab:
    id: int
    page: object
    cdp: object
    mobile: bool
    size: dict = field(default_factory=dict)
    kicks: list = field(default_factory=list)   # rappels à appeler quand la page change sans que Chromium l'annonce


class BrowserManager:
    def __init__(self, profile: Path = PROFILE_DIR, headless: bool = True):
        self.profile, self.headless = profile, headless
        self._pw = self._ctx = None
        self._lock = asyncio.Lock()
        self._ids = itertools.count(1)
        self.tabs: dict[int, Tab] = {}
        self._major = "124"
        self._opening = 0
        self._idle_task = None

    async def _ensure(self):
        async with self._lock:
            if self._ctx:
                return
            from playwright.async_api import async_playwright   # import tardif : le serveur démarre sans
            edge = find_edge()
            if not edge:
                raise BrowserError("Microsoft Edge introuvable.")
            self.profile.mkdir(exist_ok=True)
            purge_caches(self.profile)
            self._pw = await async_playwright().start()
            self._ctx = await self._pw.chromium.launch_persistent_context(
                str(self.profile), executable_path=edge, headless=self.headless,
                viewport=None,
                args=["--hide-scrollbars"])
            br = self._ctx.browser
            if br is not None:
                self._major = br.version.split(".")[0]

    def user_agent(self, mobile: bool) -> str:
        if mobile:
            return (f"Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
                    f"Chrome/{self._major}.0.0.0 Mobile Safari/537.36")
        return (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                f"Chrome/{self._major}.0.0.0 Safari/537.36")

    async def open_tab(self, url: str, mobile: bool = True, view: tuple[float, float] | None = None) -> Tab:
        url = normalize_url(url)
        self._opening += 1
        try:
            if self._idle_task:
                self._idle_task.cancel()
            await self._ensure()
            if len(self.tabs) >= MAX_TABS:
                raise BrowserError(f"Maximum {MAX_TABS} onglets : ferme-en un.")
            page = await self._ctx.new_page()
            return await self._setup_tab(page, url, mobile, view)
        finally:
            self._opening -= 1

    async def _setup_tab(self, page, url: str, mobile: bool, view=None) -> Tab:
        cdp = await self._ctx.new_cdp_session(page)
        size = fit_size(mobile, *view) if view else dict(PHONE if mobile else DESKTOP)   # dès le départ à la forme de l'écran
        await cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": size["width"], "height": size["height"], "deviceScaleFactor": 2 if mobile else 1,
            "mobile": mobile})
        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": mobile, "maxTouchPoints": 5})
        await cdp.send("Emulation.setUserAgentOverride", {"userAgent": self.user_agent(mobile)})
        tab = Tab(next(self._ids), page, cdp, mobile, dict(size))
        self.tabs[tab.id] = tab
        page.on("close", lambda *_: self._tab_gone(tab.id))
        await self._goto(tab, url)
        return tab

    def _tab_gone(self, tab_id: int):
        self.tabs.pop(tab_id, None)
        if not self.tabs and self._ctx and not self._opening:
            if self._idle_task:
                self._idle_task.cancel()
            self._idle_task = asyncio.get_running_loop().create_task(self._idle_shutdown())

    async def _idle_shutdown(self):
        await asyncio.sleep(IDLE_SECONDS)
        async with self._lock:
            if not self.tabs and not self._opening:
                await self._close()

    async def _goto(self, tab: Tab, url: str):
        url = normalize_url(url)   # hors du try : une adresse refusée doit remonter (400), pas être avalée
        try:
            await tab.page.goto(url, wait_until="commit", timeout=15000)
        except Exception:
            pass   # page d'erreur réseau affichée par le navigateur lui-même

    def get(self, tab_id: int) -> Tab:
        tab = self.tabs.get(tab_id)
        if tab is None:
            raise BrowserError("Onglet introuvable.")
        return tab

    async def info(self, tab: Tab) -> dict:
        try:
            title = await asyncio.wait_for(tab.page.title(), 2)
        except Exception:
            title = ""
        return {"id": tab.id, "title": title or tab.page.url, "url": tab.page.url, "mobile": tab.mobile}

    async def list_tabs(self) -> list[dict]:
        return [await self.info(t) for t in list(self.tabs.values())]

    async def close_tab(self, tab_id: int):
        tab = self.get(tab_id)
        self.tabs.pop(tab_id, None)
        await tab.page.close()

    async def navigate(self, tab_id: int, url: str):
        await self._goto(self.get(tab_id), url)

    async def nav(self, tab_id: int, action: str):
        page = self.get(tab_id).page
        try:
            if action == "back":
                await page.go_back(wait_until="commit", timeout=8000)
            elif action == "forward":
                await page.go_forward(wait_until="commit", timeout=8000)
            elif action == "reload":
                await page.reload(wait_until="commit", timeout=8000)
            else:
                raise BrowserError("Action inconnue.")
        except BrowserError:
            raise
        except Exception:
            pass   # pas d'historique dans ce sens, ou navigation interrompue

    async def thumbnail(self, tab_id: int) -> bytes:
        return await self.get(tab_id).page.screenshot(type="jpeg", quality=50, scale="css", timeout=4000)

    async def screencast(self, tab: Tab, on_frame, quality: int = 65):
        """Envoie les images de l'onglet. Deux sources :
        - pendant que la page bouge : les images du screencast de Chromium (jusqu'à ~60/s, définition de la page non
          multipliée) ; si le réseau est plus lent, seule la plus récente est envoyée, jamais de retard accumulé ;
        - dès qu'elle se stabilise (SETTLE s sans changement) : une capture nette à la définition réelle de l'écran
          (x2 sur téléphone). L'image nette n'est renvoyée que si elle diffère de la précédente."""
        cdp = await self._ctx.new_cdp_session(tab.page)
        scale = 2 if tab.mobile else 1
        loop = asyncio.get_running_loop()
        st = {"data": None, "moved": 0.0, "ignore": 0.0, "hash": None}
        ready, moving = asyncio.Event(), asyncio.Event()

        async def ack(params):
            try:
                await cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
            except Exception:
                pass

        recent = []   # instants des dernières images reçues

        def on_screen_frame(params):
            asyncio.create_task(ack(params))
            now = loop.time()
            if now < st["ignore"]:   # image provoquée par notre propre capture nette : ce n'est pas un changement
                return
            recent.append(now)
            while recent and now - recent[0] > BURST_WINDOW:
                del recent[0]
            if len(recent) >= BURST_FRAMES:
                # rafale (défilement, vidéo) : images rapides, un peu moins définies ; la nette suivra à l'arrêt
                st["data"] = base64.b64decode(params["data"])
                st["moved"] = now
                ready.set()
            else:
                # changement isolé (curseur qui clignote, saisie, petite animation) : directement une image nette,
                # après un court délai pour laisser une éventuelle rafale démarrer
                st["moved"] = now - SETTLE + 0.05
            moving.set()

        async def sender():
            while True:
                await ready.wait()
                ready.clear()
                data, st["data"] = st["data"], None
                if data:
                    try:
                        await on_frame(data)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        await asyncio.sleep(0.1)

        async def sharp(force: bool = False):
            st["ignore"] = loop.time() + 10   # la capture relance un signal du screencast : on l'ignore
            try:
                vv = (await cdp.send("Page.getLayoutMetrics"))["cssVisualViewport"]
                shot = await cdp.send("Page.captureScreenshot", {
                    "format": "jpeg", "quality": quality,
                    "clip": {"x": vv["pageX"], "y": vv["pageY"], "width": vv["clientWidth"],
                             "height": vv["clientHeight"],
                             # taille de sortie constante, même si la page est plus large que l'écran (sans balise viewport)
                             "scale": tab.size["width"] * scale / max(vv["clientWidth"], 1)}})
                data = base64.b64decode(shot["data"])
                h = zlib.crc32(data)
                changed = force or h != st["hash"]
                if changed:
                    st["hash"] = h
                    st["data"] = data
                    ready.set()
                return changed
            finally:
                st["ignore"] = loop.time() + 0.15

        async def settler():
            while True:
                await moving.wait()
                moving.clear()
                while loop.time() - st["moved"] < SETTLE:   # encore en mouvement : on attend
                    await asyncio.sleep(SETTLE - (loop.time() - st["moved"]) + 0.01)
                try:
                    # après un changement, on revérifie : la page a pu encore bouger pendant la capture
                    # (les images reçues pendant une capture sont ignorées)
                    for _ in range(4):
                        changed = await sharp()
                        await asyncio.sleep(0.17)
                        if not changed:
                            break
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await asyncio.sleep(0.2)   # page en navigation : on réessaie au prochain changement
                    moving.set()

        cdp.on("Page.screencastFrame", on_screen_frame)
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": quality, "everyNthFrame": 1,
                                                "maxWidth": 1600, "maxHeight": 3200})
        def kick():   # changement de taille : on redemande une image nette
            st["moved"] = loop.time()
            moving.set()
        tab.kicks.append(kick)
        tasks = [asyncio.create_task(sender()), asyncio.create_task(settler())]
        try:
            await sharp(force=True)   # première image dès la connexion (page immobile : le screencast n'émet rien)
        except Exception:
            moving.set()

        async def stop():
            for t in tasks:
                t.cancel()
            if kick in tab.kicks:
                tab.kicks.remove(kick)
            try:
                await cdp.send("Page.stopScreencast")
                await cdp.detach()
            except Exception:
                pass
        return stop

    _EDITABLE_JS = """() => {
        let a = document.activeElement;
        while (a && a.tagName === 'IFRAME') { try { a = a.contentDocument.activeElement; } catch (e) { return false; } }
        if (!a) return false;
        if (a.isContentEditable) return true;
        if (a.readOnly || a.disabled) return false;
        if (a.tagName === 'TEXTAREA') return true;
        if (a.tagName !== 'INPUT') return false;
        return !['button','checkbox','radio','submit','range','color','file','image','reset','hidden'].includes((a.type || 'text').toLowerCase());
    }"""

    async def editable_focused(self, tab: Tab) -> bool:
        """Vrai si le focus de la page est dans un champ où l'on peut écrire (toutes les iframes comprises)."""
        for frame in list(tab.page.frames):
            try:
                if await asyncio.wait_for(frame.evaluate(self._EDITABLE_JS), 1):
                    return True
            except Exception:
                continue
        return False

    async def set_viewport(self, tab: Tab, width: float, height: float):
        """Adapte la page émulée à la forme réelle de l'écran du téléphone (largeur conservée, hauteur ajustée)."""
        new = fit_size(tab.mobile, width, height)
        if abs(new["height"] - tab.size["height"]) < 2:
            return
        tab.size = new
        await tab.cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": new["width"], "height": new["height"], "deviceScaleFactor": 2 if tab.mobile else 1, "mobile": tab.mobile})
        for kick in list(tab.kicks):
            kick()

    async def handle_input(self, tab: Tab, msg: dict):
        """Même protocole que le bureau : x, y normalisés (0..1) dans la page."""
        page, t = tab.page, msg.get("t")
        w, h = tab.size["width"], tab.size["height"]
        x = min(max(float(msg.get("x", 0.5)), 0), 1) * (w - 1)
        y = min(max(float(msg.get("y", 0.5)), 0), 1) * (h - 1)
        button = "right" if msg.get("button") == "right" else "left"
        if t == "click":
            await page.mouse.click(x, y, button=button, click_count=min(int(msg.get("count", 1)), 2))
        elif t == "scroll":
            # molette (le geste tactile simulé ne défile pas dans Edge sans fenêtre) ; notches > 0 = vers le haut
            await page.mouse.move(x, y)
            if "dy" in msg:   # défilement fluide : pixels de page, suit le doigt
                await page.mouse.wheel(0, -max(-3000.0, min(3000.0, float(msg["dy"]))))
            else:
                await page.mouse.wheel(0, -float(msg.get("notches", 0)) * 100)
        elif t == "viewport":
            await self.set_viewport(tab, float(msg.get("w", 0)), float(msg.get("h", 0)))
        elif t == "key":
            combo = playwright_key([str(k) for k in msg.get("keys", [])])
            if combo:
                await page.keyboard.press(combo)
        elif t == "text":
            for i, line in enumerate(str(msg.get("text", ""))[:2000].split("\n")):
                if i:
                    await page.keyboard.press("Enter")
                if line:
                    await page.keyboard.insert_text(line)

    async def shutdown(self):
        async with self._lock:
            await self._close()

    async def _close(self):
        if self._idle_task and self._idle_task is not asyncio.current_task():
            self._idle_task.cancel()   # plus d'arrêt programmé : on s'arrête maintenant
        self._idle_task = None
        try:
            if self._ctx:
                await self._ctx.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        self.tabs.clear()
        purge_caches(self.profile)   # Edge est arrêté : plus rien ne verrouille le cache
        self._ctx = self._pw = None  # en dernier : « arrêté » signifie aussi « cache nettoyé »


def jpeg_size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size   # lit seulement l'en-tête
