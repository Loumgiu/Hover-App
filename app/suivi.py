"""Suivi permanent : le PC note tout seul comment l'image arrive sur le téléphone, et pourquoi elle se fige.

Une séance = une fenêtre ouverte sur le téléphone. On y garde un point toutes les 5 secondes et chaque gel, avec sa cause.
Rien de personnel : ni titre de fenêtre, ni adresse, ni ce qui est tapé ; seulement le nom du programme. Le fichier reste sur ce PC.
"""
import json
import logging
import time
from pathlib import Path

log = logging.getLogger("uvicorn.error")

FILE = Path(__file__).resolve().parent.parent / ".suivi.json"
KEEP, STEP, MAX_POINTS, MAX_EVENTS = 40, 5.0, 1440, 200   # séances gardées ; un point toutes les 5 s ; au plus 2 h de points par séance
RESUME = 120                                              # secondes : une reconnexion dans ce délai continue la même séance
CAUSES = {"réseau": "le réseau", "coupure": "des coupures de connexion", "téléphone": "le téléphone", "pc": "le PC"}
ROUTE = {"direct": "Tailscale direct", "peer_relay": "Tailscale par relais personnel", "relay": "Tailscale par relais partagé (lent)",
         "wifi": "Wi-Fi de la maison", "local": "ce PC", "offline": "Tailscale", "unknown": "Tailscale"}
NET = {"wifi": "Wi-Fi", "cellular": "4G/5G", "ethernet": "câble"}


class Suivi:
    def __init__(self, path: Path = FILE):
        self.path, self.dirty, self.saved_at = path, False, 0.0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.sessions = [s for s in data if isinstance(s, dict) and "debut" in s][-KEEP:]
        except (OSError, ValueError, TypeError):
            self.sessions = []
        for s in self.sessions:
            s["ouverte"] = False

    # ---- pendant une séance ----
    def open(self, hwnd: int, app: str, lost_ms: float = 0) -> dict:
        """Nouvelle séance, ou suite de la précédente si le téléphone revient après une coupure (lost_ms : durée sans image)."""
        now, last = time.time(), self.sessions[-1] if self.sessions else None
        if lost_ms > 0 and last and last.get("hwnd") == hwnd and now - last["fin"] < RESUME + lost_ms / 1000:
            last["ouverte"] = True
            last["ordre"] = last.get("ordre", 0) + 1
            self.event(last, lost_ms, "coupure")
            return last
        s = {"hwnd": hwnd, "app": app, "debut": now, "fin": now, "ouverte": True, "trajet": None, "reseau": None, "udp": False, "ordre": 0,
             "points": [], "gels": [], "nb": {}, "fige_ms": 0, "pire": 0, "trous_son": 0}
        self.sessions = (self.sessions + [s])[-KEEP:]
        self.dirty = True
        return s

    def event(self, s: dict, ms: float, cause: str) -> None:
        ms = min(round(ms), 600_000)
        s["nb"][cause] = s["nb"].get(cause, 0) + 1
        s["fige_ms"], s["pire"] = s["fige_ms"] + ms, max(s["pire"], ms)
        s["gels"] = (s["gels"] + [[round(time.time() - ms / 1000, 1), ms, cause]])[-MAX_EVENTS:]
        self.dirty = True

    def losses(self, s: dict, got: int, lost: int, fixed: int, pauses: list) -> None:
        """Paquets reçus, perdus, images réparées sans rien redemander ; silences du réseau : avec pertes (coupure) ou sans (paquets seulement en retard)."""
        p = s.setdefault("paquets", {"recus": 0, "perdus": 0, "repares": 0, "coupures": 0, "retards": 0})
        p["recus"], p["perdus"], p["repares"] = p["recus"] + got, p["perdus"] + lost, p["repares"] + fixed
        for ms, gone in pauses:
            p["coupures" if gone else "retards"] += 1
            s["silences"] = (s.get("silences", []) + [[round(time.time(), 1), ms, gone]])[-MAX_EVENTS:]
        self.dirty = True

    def ways(self, s: dict, gaps: list, way: str) -> None:
        """Battements manqués dans un sens (« bas » : PC vers téléphone, « haut » : l'inverse) : [heure du début, durée ms, battements perdus]."""
        if gaps:
            s["sens"] = (s.get("sens", []) + [[round(t, 1), ms, lost, way] for t, ms, lost in gaps])[-MAX_EVENTS:]
            self.dirty = True

    def link(self, s: dict, what: str) -> None:
        """Vie de la liaison rapide : ouverte, fermée, ou la raison de son abandon."""
        s["liaison"] = (s.get("liaison", []) + [[round(time.time(), 1), what]])[-40:]
        self.dirty = True

    def big(self, s: dict, trips: list) -> None:
        """Grosses images : [heure d'arrivée, sorte, Ko, durée du trajet en ms]. Dit si un gel vient du poids d'une image."""
        if trips:
            s["grosses"] = (s.get("grosses", []) + [list(t) for t in trips])[-MAX_EVENTS:]
            self.dirty = True

    def tick(self, s: dict, snap: dict, route: str | None, udp: bool, phone: dict) -> None:
        """Chaque seconde, avec les mesures du moment."""
        now = time.time()
        s["fin"] = now
        s["trajet"], s["udp"] = route or s["trajet"], bool(udp)
        s["reseau"] = phone.get("net") or s["reseau"]
        s["trous_son"] = max(s["trous_son"], int(phone.get("trous") or 0))
        s["muet"] = max(s.get("muet", 0), int(phone.get("muet") or 0))
        if not s["points"] or now - s["points"][-1][0] >= STEP:
            s["points"] = (s["points"] + [[round(now), snap.get("fps") or 0, snap.get("total"), snap.get("kbps") or 0, snap.get("rtt"), snap.get("level") or 0]])[-MAX_POINTS:]
            self.dirty = True

    def close(self, s: dict, order: int) -> None:
        if s.get("ordre", 0) == order:          # sinon : le téléphone est déjà revenu par une nouvelle liaison, la séance continue
            s["ouverte"], s["fin"], self.dirty = False, time.time(), True

    # ---- fichier ----
    def dump(self) -> str | None:
        """Texte à écrire s'il y a du nouveau (30 s au moins entre deux écritures pendant une séance)."""
        now = time.monotonic()
        if not self.dirty or (now - self.saved_at < 30 and any(s["ouverte"] for s in self.sessions)):
            return None
        self.dirty, self.saved_at = False, now
        return json.dumps(self.sessions, ensure_ascii=False, separators=(",", ":"))

    def write(self, text: str) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            log.info("[suivi] écriture impossible (%s)", e)

    def clear(self) -> None:
        self.sessions = [s for s in self.sessions if s["ouverte"]]
        self.dirty, self.saved_at = True, 0.0

    # ---- lecture ----
    def view(self, count: int = 10) -> list[dict]:
        return [{**{k: v for k, v in s.items() if k not in ("hwnd", "ordre", "points", "gels", "silences", "sens", "liaison", "grosses")}, **verdict(s), "bandes": strip(s), "gels": s["gels"][-15:][::-1],
                 "trajet": ROUTE.get(s["trajet"], "—"), "reseau": NET.get(s["reseau"]) if s["trajet"] != "wifi" else None, "dernier": s["points"][-1] if s["points"] else None}
                for s in reversed(self.sessions[-count:])]

    def text(self, count: int = 3) -> str:
        """Résumé à la suite du diagnostic à copier."""
        out = []
        for s in reversed(self.sessions[-count:]):
            v, pts = verdict(s), [p for p in s["points"] if p[1] > 3]
            med = lambda i: next(iter(sorted(p[i] for p in pts if p[i] is not None)[len([p for p in pts if p[i] is not None]) // 2:]), "—")
            out.append(f"{time.strftime('%d/%m %H:%M', time.localtime(s['debut']))} · {s['app']} · {v['duree']} s · {ROUTE.get(s['trajet'], '—')}"
                       f"{' · ' + NET[s['reseau']] if s['reseau'] in NET else ''} · {'UDP' if s['udp'] else 'liaison standard'}{' · lecteur ' + s['lecteur'] if s.get('lecteur') else ''}\n"
                       f"  {v['phrase']}\n  médianes : {med(1)} images/s, retard {med(2)} ms, {med(3)} kbit/s, aller-retour {med(4)} ms ; trous de son : {s['trous_son']}, longs silences : {s.get('muet', 0) / 1000:.1f} s")
            if len(s.get("liaison", [])) > 1:
                out.append("  liaison rapide : " + " ; ".join(f"{time.strftime('%H:%M:%S', time.localtime(t))} {w}" for t, w in s["liaison"][-12:]))
            out += [f"  {time.strftime('%H:%M:%S', time.localtime(t))} image figée {ms} ms ({cause}{blocked_way(s, t, ms)}{big_image(s, t, ms)})" for t, ms, cause in s["gels"][-12:]]
        return "Suivi des dernières séances :\n" + "\n".join(out) if out else ""


def blocked_way(s: dict, t: float, ms: float) -> str:
    """Quel sens de la liaison était bloqué pendant ce gel ? Le gel est connu avec un peu de retard (jusqu'à 1,5 s) : on cherche aussi juste avant."""
    if "sens" not in s:
        return ""
    ways = {w for at, long, _, w in s["sens"] if long >= 0.4 * ms and at < t + ms / 1000 and at + long / 1000 > t - 1.5}
    return ", " + ("les deux sens bloqués" if len(ways) == 2 else "réception bloquée" if "bas" in ways else "réponses bloquées" if ways else "aucun sens bloqué")


def big_image(s: dict, t: float, ms: float) -> str:
    """Une grosse image occupait-elle la liaison pendant ce gel ?"""
    over = [g for g in s.get("grosses", []) if g[3] >= 0.4 * ms and g[0] - g[3] / 1000 < t + ms / 1000 and g[0] > t - 0.5]
    if not over:
        return ""
    _, sort, size, took = max(over, key=lambda g: g[3])
    return f", image {sort} de {size} Ko en route pendant {took} ms"


def verdict(s: dict) -> dict:
    """La séance en une phrase, avec un niveau : bien, moyen, mauvais."""
    n, length = sum(s["nb"].values()), max(1, round(s["fin"] - s["debut"]))
    if not n:
        return {"niveau": "bien", "phrase": "Aucun gel de l'image.", "duree": length, "gels_nb": 0}
    sums = {}
    for _, ms, cause in s["gels"]:
        sums[cause] = sums.get(cause, 0) + ms
    main = max(sums, key=sums.get)
    seconds = f"{s['fige_ms'] / 1000:.1f}".replace(".", ",")
    level = "mauvais" if s["fige_ms"] / 1000 > 0.03 * length or s["pire"] > 2000 else "moyen"
    return {"niveau": level, "duree": length, "gels_nb": n,
            "phrase": f"{n} gel{'s' if n > 1 else ''}, {seconds} s au total, le pire de {s['pire'] / 1000:.1f} s".replace(".", ",") + f". Cause principale : {CAUSES[main]}."}


def strip(s: dict, slots: int = 60) -> list[int]:
    """Frise de la séance en 60 cases au plus : 0 écran calme, 1 fluide, 2 en retard, 3 image figée."""
    pts = s["points"]
    if not pts:
        return []
    start, span = pts[0][0] - STEP, max(STEP, s["fin"] - pts[0][0] + STEP)
    slots = max(1, min(slots, len(pts)))
    out = [0] * slots
    place = lambda t: min(slots - 1, max(0, int((t - start) / span * slots)))
    for t, fps, total, *_ in pts:
        out[place(t)] = max(out[place(t)], 0 if fps < 4 else 2 if (total or 0) > 180 else 1)
    for t, ms, _ in s["gels"]:
        for i in range(place(t), place(t + ms / 1000) + 1):
            out[i] = 3
    return out
