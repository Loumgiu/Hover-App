"""« Mes PC » de l'application Android posé sur la vraie page du PC, dans un navigateur. MainActivity est imitée par la page hôte :
mêmes appels (Pont, HoverApp, Seuil), dans le même ordre."""
import json
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
STYLES = ["levitation", "machine", "affiche", "immersion", "volets", "horizon"]
HOTE = """<!DOCTYPE html><meta name=viewport content="width=device-width,initial-scale=1"><style>body{margin:0;background:#000;overflow:hidden}iframe{position:fixed;inset:0;width:100%;height:100%;border:0}</style>
<iframe id=web></iframe><iframe id=front hidden></iframe><script>
const o = Object.fromEntries(new URLSearchParams(location.search)), $ = i => document.getElementById(i), web = $('web'), front = $('front');
const J = window.J = { log: [], look: o.look || '', now: +o.now, covering: false, ready: false, later: [], lock: o.lock || '' }, PCS = [{ slot: 0, name: 'FIXE', up: null }, { slot: 3, name: 'Port"able</b>', up: null }];
const js = c => J.ready ? front.contentWindow.eval(c) : J.later.push(c), show = () => { J.covering = true; front.hidden = false; }, pcs = JSON.stringify(PCS), style = () => JSON.stringify(J.look || 'levitation');
const load = s => { J.now = s; if (s === 3) setTimeout(() => js(`Seuil.fail("Impossible de joindre ce PC")`), 700); else web.src = '/' + (o.vieux ? '?vieux' : ''); };
web.onload = () => { if (J.now === 0 && typeof web.contentWindow.arriveGo !== 'function') js('Seuil.arrive([], true)'); };
window.Pont = { ready() { J.ready = true; J.later.forEach(js); J.later = []; }, pick(s) { J.log.push('pick ' + s); load(s); }, edit(s) { J.log.push('edit ' + s); }, add() { J.log.push('add'); }, reveal(d) { J.log.push('reveal ' + d); setTimeout(() => { const w = web.contentWindow; J.gele = w.document.body.classList.contains('gele'); w.arriveGo && w.arriveGo(d); }, 20); }, done() { J.covering = false; front.hidden = true; J.log.push('done'); }, haptic() {} };
window.HoverApp = { look: () => J.look, setLook(k) { J.look = k; }, pcName: () => 'FIXE', host: () => 'x', version: () => '9', haptic() {}, pairedId: () => o.id || '', arrived(r, plain) { J.log.push('arrived ' + JSON.parse(r).length + ' ' + plain + ' ' + J.covering); if (!J.covering) return false; setTimeout(() => js(`Seuil.arrive(${r},${plain})`), 5); return true; },
  sign() { setTimeout(() => o.id === 'refus' ? web.contentWindow.onSigned(null, 'Annulé') : web.contentWindow.onSigned('sig'), 400); }, disconnect() { J.now = -1; show(); js(`Seuil.list(${style()},${pcs},null)`); setTimeout(() => { if (J.now < 0) web.src = 'about:blank'; }, 400); } };
front.src = '/seuil/seuil.html'; show(); js(`Seuil.launch(${style()},${pcs},${J.now < 0 ? null : J.now})`); if (J.now >= 0) load(J.now);
</script>"""


class Page(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        chemin, nom = self.path.split("?")[0], self.path.split("?")[0].rsplit("/", 1)[-1]
        if chemin == "/hote":
            self.send_response(200); self.send_header("content-type", "text/html"); self.end_headers(); self.wfile.write(HOTE.encode()); return
        if chemin == "/" and "vieux" in self.path:   # PC pas encore à jour : sa page ne connaît pas « Mes PC »
            t = (ROOT / "static/index.html").read_text("utf-8").replace("function arriveGo", "function inconnu").replace("A.arrived", "A.rien").replace("HoverApp.arrived", "HoverApp.rien")
            self.send_response(200); self.send_header("content-type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(t.encode()); return
        if chemin == "/":
            self.path = "/static/index.html"
        elif chemin.startswith("/seuil/"):
            self.path = ("/static/fonts/" if nom.endswith("woff2") else "/android/assets/") + nom
        super().do_GET()


@pytest.fixture(scope="module")
def ouvrir():
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: Page(*a, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fen = [{"hwnd": i, "title": f"Titre {i}", "process": f"p{i}", "app": f"Appli {i}", "category": "Autres", "minimized": i == 4, "icon": None} for i in (1, 2, 3, 4)]
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge")

        def faire(taille=(360, 780), pin=False, calme=False, **o):
            def api(route):
                a = route.request.url.split("/api/")[1].split("?")[0]
                rep = {"status": {"pin_required": pin, "unlocked": not pin, "categories": [], "version": "x"}, "windows": fen, "apps": [], "levels": {"volume": 50, "brightness": 50, "muted": False, "listening": False, "apps": []},
                       "device/challenge": {"nonce": "n"}, "device/login": {"token": "t", "unlocked": True}}.get(a)
                if a.endswith("/thumb"):
                    return route.fulfill(status=204)
                route.fulfill(status=200 if rep is not None else 404, body=json.dumps(rep if rep is not None else {"detail": "x"}), content_type="application/json")
            c = nav.new_context(viewport={"width": taille[0], "height": taille[1]}, has_touch=True, is_mobile=True, reduced_motion="reduce" if calme else "no-preference"); g = c.new_page(); g.erreurs = []
            g.set_default_timeout(8000); g.on("pageerror", lambda e: g.erreurs.append(str(e))); g.route("**/api/**", api)
            c.add_init_script("if (parent !== window) { if (location.pathname.includes('seuil')) window.Pont = parent.Pont; else window.HoverApp = parent.HoverApp; } if (!localStorage.rd_token) localStorage.setItem('rd_token', 't');")
            g.goto(f"http://127.0.0.1:{srv.server_port}/hote?" + "&".join(f"{k}={v}" for k, v in o.items()))
            return g
        yield faire
        nav.close()
    srv.shutdown()


DANS = lambda x, f="front": f"document.getElementById('{f}').contentWindow.eval({json.dumps(x)})"
phase = lambda g, p: g.wait_for_function(f"J.ready && {DANS('Seuil.phase()')} === '{p}'")
ouvert = lambda g: g.wait_for_function("!J.covering && !document.getElementById('web').contentWindow.document.body.classList.contains('arrive')")
mot = lambda g, f: g.evaluate(DANS("(() => { const r = (window.Seuil ? Seuil.root : document.getElementById('home')).querySelector('.wm').getBoundingClientRect(); return [r.x, r.y, r.width].map(Math.round); })()", f))


@pytest.mark.parametrize("style", STYLES)
def test_lancement_quitter_choisir_et_pc_eteint(ouvrir, style):
    g = ouvrir(look=style, now=0)
    ouvert(g)   # lancement direct sur le dernier PC
    n = {"levitation": 1, "machine": 2}.get(style, 4)
    assert g.evaluate("J.log") == [f"arrived {n} false true", "reveal true", "done"] and g.evaluate("J.gele")
    assert g.evaluate(DANS("[document.documentElement.dataset.skin, document.getElementById('home').classList.contains('on')]", "web")) == [style, True]
    g.wait_for_timeout(60); assert g.evaluate(DANS("document.getElementById('skinHome').getAnimations({ subtree: true }).filter(a => a.playState === 'running').length", "web")) == 0   # l'arrivée ne se rejoue pas
    accueil = mot(g, "web")
    g.evaluate(DANS("disconnect()", "web")); phase(g, "liste")
    assert all(abs(a - b) <= 1 for a, b in zip(mot(g, "front"), accueil))   # le mot « Hover » ne bouge pas d'un écran à l'autre
    g.evaluate(DANS("Seuil.up(0, true)")); g.evaluate(DANS("Seuil.up(3, false)"))
    f = g.frame_locator("#front")
    assert f.locator(".pc:not(.add) .choix b").all_text_contents() == ["FIXE", 'Port"able</b>'] and f.locator(".etat").all_text_contents() == ["En ligne", "Éteint"]
    f.locator(".mod").nth(1).tap(force=True); f.locator(".add .choix").tap(force=True); g.evaluate("J.log = []")
    f.locator(".choix").nth(1).tap(position={"x": 60, "y": 150 if style == "volets" else 50}, force=True); g.wait_for_function("J.log.length")   # PC éteint : retour à la liste, avec l'explication
    phase(g, "attend"); phase(g, "liste"); assert "Impossible de joindre" in g.evaluate(DANS("Seuil.root.textContent")) and g.evaluate("J.covering")
    assert g.evaluate(DANS("Seuil.root.getAnimations({ subtree: true }).filter(a => !a.animationName).length")) == 0
    f.locator(".choix").first.tap(position={"x": 60, "y": 150 if style == "volets" else 50}, force=True); ouvert(g)
    assert g.evaluate("J.log") == ["pick 3", "pick 0", f"arrived {n} false true", "reveal false", "done"] and not g.erreurs


def test_un_appui_passe_l_animation_sans_ouvrir_de_pc(ouvrir):
    g = ouvrir(look="immersion", now=-1)
    phase(g, "lance"); g.wait_for_timeout(150); g.touchscreen.tap(180, 330); phase(g, "liste"); g.wait_for_timeout(300)
    assert g.evaluate("J.log") == [] and not g.erreurs


@pytest.mark.parametrize("o,attendu", [
    ({"id": "abc"}, ["arrived 4 false true", "reveal true", "done"]),          # empreinte acceptée : l'accueil arrive
    ({"id": "refus"}, ["arrived 0 true true", "reveal true", "done"]),         # refusée : l'écran de connexion apparaît
    ({"pin": True}, ["arrived 0 true true", "reveal true", "done"]),           # il faut le PIN
    ({"vieux": 1}, ["reveal true", "done"]),                                    # PC pas à jour : simple fondu
    ({"calme": True}, ["arrived 4 false true", "reveal true", "done"]),        # animations réduites sur le téléphone
    ({"taille": (800, 360)}, ["arrived 4 false true", "reveal true", "done"])])
def test_chaque_situation_montre_la_page(ouvrir, o, attendu):
    g = ouvrir(look="volets", now=0, **o); ouvert(g)
    verrou = attendu[0].startswith("arrived 0")
    assert g.evaluate("J.log") == attendu and not g.erreurs
    assert g.evaluate(DANS("['lock', 'home'].map(i => document.getElementById(i).classList.contains('on'))", "web")) == [verrou, not verrou]


def test_style_partage_et_fichiers_de_l_application(ouvrir):
    g = ouvrir(now=0); ouvert(g)
    assert g.evaluate("J.look") == "levitation"
    g.evaluate(DANS("Skin.set('horizon')", "web")); assert g.evaluate("J.look") == "horizon"
    g.evaluate(DANS("disconnect()", "web")); phase(g, "liste"); assert g.evaluate(DANS("Seuil.root.dataset.st")) == "horizon" and not g.erreurs
    java = "".join(f.read_text("utf-8") for f in (ROOT / "android/src").rglob("*.java")); page = (ROOT / "android/assets/seuil.html").read_text("utf-8"); accueil = (ROOT / "static/index.html").read_text("utf-8")
    for nom in re.findall(r"Pont\.(\w+)\(", page) + ["look", "setLook", "arrived"]:
        assert re.search(rf"@JavascriptInterface\s+public \w+ {nom}\(", java), nom
    for nom in set(re.findall(r'"Seuil\.(\w+)\(', java)):
        assert re.search(rf"\b{nom}\b", (ROOT / "android/assets/seuil.js").read_text("utf-8").split("Object.assign(S,")[1]), nom
    assert "function arriveGo" in accueil and all(f'"Hover{s.capitalize()}"' in (ROOT / "android/res/values/styles.xml").read_text("utf-8") for s in STYLES)
