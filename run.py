"""Lance le serveur et affiche l'adresse à ouvrir sur le téléphone."""
import argparse
import getpass
import os
import sys
import time

import uvicorn

from app import auth, logsafe, netopt, pin, secure, tailnet


def ask_pin(gate: pin.PinGate) -> None:
    while True:
        p1 = getpass.getpass("Choisis un code PIN (4 à 8 chiffres) : ")
        if p1 != getpass.getpass("Confirme le PIN : "):
            print("  Les deux saisies diffèrent, on recommence.")
            continue
        try:
            gate.set_pin(p1)
            print("  PIN enregistré (haché, jamais stocké en clair).")
            return
        except ValueError as e:
            print(f"  {e}")


class Dated:
    """Fichier journal qui note l'heure au début de chaque ligne."""
    def __init__(self, file):
        self.file, self.fresh = file, True

    def write(self, text: str) -> int:
        for line in text.splitlines(keepends=True):
            self.file.write((time.strftime("%d/%m %H:%M:%S ") if self.fresh and line.strip() else "") + logsafe.mask(line))   # aucun secret dans le journal
            self.fresh = line.endswith("\n")
        return len(text)

    def __getattr__(self, name):
        return getattr(self.file, name)


def log_to(path: str) -> None:
    """Lancement sans fenêtre (pythonw) : tout ce qui s'affichait va dans ce fichier ; le précédent est gardé en « .1 »."""
    if os.path.exists(path):
        try:
            os.replace(path, path + ".1")
        except OSError:
            pass
        logsafe.mask_file(path + ".1")
    sys.stdout = sys.stderr = Dated(open(path, "w", encoding="utf-8", buffering=1))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--set-pin", action="store_true", help="définir ou changer le PIN")
    p.add_argument("--tailscale-only", action="store_true",
                   help="n'écouter que sur l'adresse Tailscale (invisible sur le Wi-Fi)")
    p.add_argument("--https", action="store_true", help="HTTPS avec le certificat Tailscale (nécessite MagicDNS + HTTPS activés)")
    p.add_argument("--log", metavar="FICHIER", help="écrire dans ce fichier plutôt qu'à l'écran (démarrage automatique)")
    a = p.parse_args()
    if a.log:
        log_to(a.log)
    gate = pin.PinGate()
    if a.set_pin or (not gate.configured and sys.stdin and sys.stdin.isatty()):
        ask_pin(gate)
    if not gate.configured:
        print("  ATTENTION : aucun PIN défini, seul le jeton protège l'accès (lance avec --set-pin).")

    cli = tailnet.find_cli()
    ts_ip = dns = None
    try:
        if cli:
            try:
                ts_ip = tailnet.get_ip(cli)
                dns = tailnet.get_dns_name(cli)
            except tailnet.TailscaleError as e:
                if a.tailscale_only or a.https:
                    raise
                print(f"  Tailscale pas prêt ({e}) : Hover démarre quand même.")
        elif a.tailscale_only or a.https:
            raise tailnet.TailscaleError("Tailscale n'est pas installé.")
        host = tailnet.choose_host(a.host, a.tailscale_only, ts_ip)
        ssl = {}
        if a.https:
            if not dns:
                raise tailnet.TailscaleError("Nom DNS Tailscale introuvable (MagicDNS activé ?).")
            ssl = dict(zip(("ssl_certfile", "ssl_keyfile"), tailnet.ensure_cert(cli, dns)))
    except tailnet.TailscaleError as e:
        sys.exit(f"\n  Erreur : {e}\n")
    if not cli:
        print("  (Tailscale non installé : accès Wi-Fi seulement)")
    elif not ts_ip and not a.tailscale_only:
        print("  (Tailscale installé mais non connecté : accès Wi-Fi seulement)")

    scheme, tok = ("https" if a.https else "http"), auth.load_token()
    print()
    if ts_ip:
        print(f"  Tailscale (partout) :  {scheme}://{dns if a.https else ts_ip}:{a.port}/?token={tok}")
    if not a.tailscale_only:
        print(f"  Wi-Fi maison        :  {scheme}://{tailnet.lan_ip()}:{a.port}/?token={tok}"
              + ("   (certificat valable pour le nom Tailscale seulement)" if a.https else ""))
    print(f"  Associer un téléphone (à ouvrir sur ce PC) :  http://127.0.0.1:{a.port}/pc")
    print()
    netopt.enable_nodelay()   # les petits messages partent tout de suite (voir app/netopt.py)
    from app.main import app
    options = dict(host=host, port=a.port, ws_ping_interval=10, ws_ping_timeout=10)   # téléphone disparu : libéré en 20 s
    if ssl:   # --https : certificat Tailscale, tout est déjà chiffré
        uvicorn.run(secure.Guard(app), **options, **ssl)
    else:
        cert, app.state.tls = secure.load_cert()
        secure.Server(uvicorn.Config(secure.Guard(app), **options), cert).run()
