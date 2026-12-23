"""Les styles à glisser du doigt (Immersion, Volets, Horizon), dans un vrai navigateur, avec un faux PC."""
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


class Page(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.path.split("?")[0] == "/":
            self.path = "/static/index.html"
        super().do_GET()


@pytest.fixture(scope="module")
def ouvrir():
    from playwright.sync_api import sync_playwright
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Page, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge")

        def faire(style):
            vus = {"ordre": None, "ferme": [], "niveaux": {"volume": 50, "brightness": 50, "muted": False, "listening": False, "apps": []}, "erreurs": []}
            fen = [{"hwnd": i, "title": f"Titre {i}", "process": f"p{i}", "app": f"Appli {i}", "category": "Autres", "minimized": i == 4, "icon": None} for i in (1, 2, 3, 4)]

            def api(route):
                q, chemin = route.request, route.request.url.split("/api/")[1].split("?")[0]
                rep = {"status": {"pin_required": False, "unlocked": True, "categories": [], "version": "x"}, "windows": fen, "apps": [], "levels": vus["niveaux"]}.get(chemin)
                if chemin == "windows/order":
                    vus["ordre"] = json.loads(q.post_data)["hwnds"]; rep = {"ok": True}
                    fen.sort(key=lambda w: vus["ordre"].index(w["hwnd"]) if w["hwnd"] in vus["ordre"] else 99)
                elif chemin.endswith("/close"):
                    h = int(chemin.split("/")[1]); vus["ferme"].append(h); fen[:] = [w for w in fen if w["hwnd"] != h]; rep = {"closing": True}
                elif chemin == "levels" and q.method == "POST":
                    vus["niveaux"].update(json.loads(q.post_data))
                elif chemin.endswith("/thumb"):
                    return route.fulfill(status=204)
                route.fulfill(status=200 if rep is not None else 404, body=json.dumps(rep if rep is not None else {"detail": "x"}), content_type="application/json")

            g = nav.new_context(viewport={"width": 360, "height": 780}, has_touch=True, is_mobile=True).new_page()
            g.set_default_timeout(5000); g.on("pageerror", lambda e: vus["erreurs"].append(str(e))); g.route("**/api/**", api)
            g.add_init_script(f"localStorage.setItem('rd_skin','{style}');localStorage.setItem('rd_token','t')")
            g.goto(f"http://127.0.0.1:{srv.server_port}/"); g.wait_for_selector(".fen.on")
            return g, vus
        yield faire
        nav.close()
    srv.shutdown()


def glisser(g, x0, y0, x1, y1, tenir=0):
    c = g.context.new_cdp_session(g)
    c.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y0}]}); g.wait_for_timeout(tenir)
    for i in range(1, 11):
        c.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * i / 10, "y": y0 + (y1 - y0) * i / 10}]}); g.wait_for_timeout(16)
    c.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); g.wait_for_timeout(700)


choisie = "document.querySelector('.fen.on').getAttribute('aria-label')"
GESTES = {"immersion": (300, 330, 160, 330), "volets": (40, 400, 235, 400), "horizon": (180, 430, 180, 540)}


@pytest.mark.parametrize("style", GESTES)
def test_choisir_deplacer_fermer_ouvrir(ouvrir, style):
    g, vus = ouvrir(style)
    assert g.evaluate(choisie).startswith("Appli 1")
    glisser(g, *GESTES[style])
    depart = g.evaluate(choisie)
    assert depart.startswith("Appli 3" if style == "volets" else "Appli 2")
    b = g.locator(".fen.on").bounding_box(); x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] * .6
    glisser(g, x, y, *{"immersion": (x + 150, y), "volets": (30, y), "horizon": (x, y - 110)}[style], tenir=500)   # appui long : elle change de place
    assert vus["ordre"] == ([3, 1, 2] if style == "volets" else [1, 3, 2]) and g.evaluate(choisie) == depart
    croix = g.locator(".fen.on .winX"); croix.tap(); assert not vus["ferme"]
    croix.tap(); g.wait_for_function("document.querySelectorAll('.fen').length === 3")
    assert vus["ferme"] == [int(depart.split(",")[0][-1])]
    b = g.locator(".fen.on").bounding_box(); g.touchscreen.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] * .6)
    g.wait_for_selector("#view.on")
    g.locator("#fab").tap(); g.wait_for_timeout(500)
    # l'appui qui ouvre le menu ne doit rien lancer dans le menu apparu sous le doigt
    assert g.evaluate("[$('view').classList.contains('menu'), !!aws, $('view').classList.contains('keysOn'), $('view').classList.contains('pad')]") == [True, False, False, False]
    g.locator("#fsKeys").tap(); assert g.evaluate("$('view').classList.contains('keysOn')")
    assert not vus["erreurs"]


@pytest.mark.parametrize("style", GESTES)
def test_son_et_luminosite(ouvrir, style):
    g, vus = ouvrir(style)
    g.locator(".dockbar button", has_text="Son").tap(); g.wait_for_timeout(900)
    if style == "horizon":   # le soleil vers le bas, puis la mer vers le haut
        glisser(g, 260, 250, 260, 330); glisser(g, 100, 470, 100, 300)
    else:
        for n, haut in (("#pcLum", .8), ("#pcVol", .2)):
            b = g.locator(n).bounding_box(); x = b["x"] + b["width"] / 2; glisser(g, x, b["y"] + b["height"] / 2, x, b["y"] + b["height"] * haut)
    assert vus["niveaux"]["brightness"] < 40 and vus["niveaux"]["volume"] > 60
    g.locator("#pcSheet .reset").last.tap(); assert not g.evaluate("$('pcSheet').classList.contains('open')") and not vus["erreurs"]
