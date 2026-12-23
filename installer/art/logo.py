"""Dessine le logo de Hover (un H en relief qui plane) et toutes ses icônes : page web, Windows, Android, installateur.
Usage : python installer/art/logo.py, puis python installer/art/render.py pour l'image de l'installateur."""
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
TOP, EDGE = "#ff6a4d", "#c23f26"
H = ("M20 0H60A20 20 0 0 1 80 20V84H170V20A20 20 0 0 1 190 0H230A20 20 0 0 1 250 20V230A20 20 0 0 1 230 250H190A20 20 0 0 1 170 230"
     "V164H80V230A20 20 0 0 1 60 250H20A20 20 0 0 1 0 230V20A20 20 0 0 1 20 0Z")


def h(cy, fill):
    return f'<path d="{H}" fill="{fill}" transform="matrix(.866 .5 -.866 .5 256 {cy - 125})"/>'


def mark(shadow=True, thick=38):   # l'ombre au sol, l'épaisseur, puis le dessus
    return (h(346, "rgba(4,23,29,.6)") if shadow else "") + "".join(h(214 + d, EDGE) for d in range(thick, 0, -2)) + h(214, TOP)


BACK = ('<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0b2c35"/><stop offset="1" stop-color="#1b5a67"/></linearGradient></defs>'
        '<rect width="512" height="512" rx="{r}" fill="url(#g)"/>')


def svg(body, scale=1.0, dy=0, back=None):   # le dessin occupe 95 à 471 px de haut : centré autour de 283
    art = f'<g transform="translate(256 {256 + dy}) scale({scale}) translate(-256 -278)">{body}</g>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">{BACK.format(r=back) if back is not None else ""}{art}</svg>'


FULL = svg(mark(), .93, back=116)                              # coins arrondis
SMALL = svg(mark(False, 46), 1.12, 40, back=104)               # très petites tailles : sans ombre, plus gros
SQUARE = svg(mark(), .74, back=0)                              # Android web : tout le carré, dessin dans la zone toujours visible
FRONT = svg(mark(), .66)                                       # application Android : premier plan seul, le système découpe la forme
MONO = svg(h(270, "#fff"), .72)                                # icônes « à thème » d'Android 13 : une seule couleur

if __name__ == "__main__":
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        page = b.new_page(viewport={"width": 512, "height": 512})

        def draw(art, size):
            page.set_viewport_size({"width": size, "height": size})
            page.set_content(f"<style>body{{margin:0}}svg{{display:block;width:{size}px;height:{size}px}}</style>{art}")
            return Image.open(io.BytesIO(page.screenshot(omit_background=True))).convert("RGBA")

        st, res = ROOT / "static", ROOT / "android" / "res" / "mipmap-xxxhdpi"
        res.mkdir(exist_ok=True)
        draw(FULL, 192).save(st / "icon-192.png")
        draw(FULL, 512).save(st / "icon-512.png")
        draw(SQUARE, 512).convert("RGB").save(st / "icon-maskable-512.png")
        ico = [draw(SMALL if s < 64 else FULL, s) for s in (16, 20, 24, 32, 40, 48, 64, 256)]
        ico[-1].save(st / "hover.ico", append_images=ico[:-1], sizes=[i.size for i in ico])
        draw(FRONT, 432).save(res / "ic_front.png")
        draw(MONO, 432).save(res / "ic_mono.png")
        b.close()
    (Path(__file__).resolve().parent / "logo.svg").write_text(FULL, encoding="utf-8")
