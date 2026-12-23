# Hover — bureau à distance Windows pour téléphone (anciennement RemoteDesk)

Bureau à distance : liste des fenêtres du PC Windows, flux d'image, clic / molette / clavier / texte depuis un téléphone.

## Lancer
```powershell
python -m venv $HOME\.venvs\hover          # chemin court : le chemin du projet peut dépasser 260 caractères
$HOME\.venvs\hover\Scripts\python -m pip install -r requirements.txt
$HOME\.venvs\hover\Scripts\python run.py   # affiche l'adresse à ouvrir sur le téléphone
```
Le jeton est généré au premier lancement dans `.token` (ignoré par Git) ou lu dans `HOVER_TOKEN`.
Au premier lancement dans un terminal, le serveur demande un **PIN de 4 à 8 chiffres** (haché dans `.pin`, ignoré par Git).
`python run.py --set-pin` le change. Après 5 erreurs : blocage de 5 minutes. Les sessions durent 12 h et sont perdues au redémarrage.

## Associer un téléphone
Raccourci **Hover** du Bureau (ou `http://127.0.0.1:8000/pc` sur le PC) > « Associer un téléphone », puis scanner le QR code. Application Android version 4 requise.
- Chaque téléphone crée sa clé dans sa puce de sécurité (Android Keystore) ; le PC ne garde que la clé publique (`.devices.json`, ignoré par Git). « Retirer » coupe l'accès, même en cours.
- Le code (60 bits) sert une fois, pendant 10 minutes, et s'annule après 5 erreurs. Il n'est jamais envoyé : téléphone et PC prouvent qu'ils le connaissent (HMAC).
- À la connexion, le téléphone signe un défi unique après l'empreinte (ou le code de l'écran), ce qui remplace le PIN. Sans verrouillage d'écran, le PIN reste demandé.
- `/pc` n'accepte que les demandes venant du PC lui-même. « Ancien accès par lien » se désactive dans cette fenêtre.
- En Wi-Fi sans Tailscale, les échanges restent en HTTP non chiffré, comme avant : préférer Tailscale.
- Code : `app/devices.py`, `app/pc_routes.py`, `static/pc.html`, `static/pair.html`, `android/.../Pairing.java`.

Application pas encore installée : la page ouverte par le QR code ajoute l'adresse et le code dans l'APK pendant le téléchargement (bloc de signature, sans
l'invalider, et sur le téléphone lui-même : le code ne passe pas par le réseau). À la première ouverture, l'application propose directement ce PC (`Gift.java`).

## Installateur Windows
`Hover-Setup.exe` contient Hover, Python et l'APK : rien d'autre à installer. Il s'installe pour l'utilisateur dans `%LOCALAPPDATA%\Programs\Hover`, propose le démarrage automatique,
le raccourci et la règle du pare-feu, puis ouvre la fenêtre d'association. Le téléphone télécharge l'APK depuis le PC en scannant le QR code.
Si Tailscale manque, un écran explique à quoi il sert et propose de l'installer (winget, sinon la page officielle) ; la fenêtre Hover guide ensuite la connexion et le téléphone.
Une mise à jour s'installe par-dessus et garde les téléphones associés ; la désinstallation passe par les paramètres de Windows.
Fabrication (Python 3.11, Inno Setup 6, APK déjà compilé) : `python installer/build.py 1.0.0` → `installer/dist/Hover-Setup.exe`.
Avec `--essai` : même installateur sous un autre nom et sur le port 8016, pour l'essayer à côté du vrai Hover.
Le fichier n'est pas signé : Windows peut afficher « éditeur inconnu ».

## Plusieurs PC
L'application (version 5) garde une liste « Mes PC », avec une clé par PC ; « Déconnexion » y ramène. Chaque PC a son port local (18731, 18732…), donc ses propres réglages. Le style, lui, est commun à tous les PC depuis la version 9 (`HoverApp.look` / `setLook`).

Version 9 : « Mes PC » et ses animations sont une page livrée dans l'APK (`android/assets/seuil.*`, affichée par `Threshold.java`) et posée par-dessus celle du PC. Quand l'accueil est prêt, la page appelle `HoverApp.arrived(rectangles)`, « Mes PC » s'efface et rappelle `arriveGo()`, qui lance l'arrivée des fenêtres (fin de `static/skins.css`). Un PC pas à jour a un simple fondu. Tests : `tests/test_seuil.py`.

Liaison chiffrée (version 10) : le PC a son certificat (`.tls.pem`, à ne jamais partager) et l'application en retient l'empreinte, lue dans le QR code, ou demandée une fois par Tailscale pour un téléphone déjà associé. Le même port sert le chiffré et le clair (`app/secure.py`) ; le clair n'est accepté que depuis le PC et Tailscale, plus l'association et le téléchargement de l'application. Demandes limitées à 256 Ko, 30 essais de connexion par minute et par appareil. Tests : `tests/test_secure.py`.
Installer Hover sur un autre PC Windows : lancer `Hover-Setup.exe`. Sans installateur : copier ou cloner le projet, puis dans son dossier `powershell -ExecutionPolicy Bypass -File install.ps1`
(Python, dépendances, démarrage automatique, raccourci ; l'ancien accès par lien y est fermé d'office). Ensuite, scanner son QR code.
`android/build/` n'est pas versionné : sur ce PC, « Installer Hover » ne marche que si `Hover.apk` y a été copié.

## Accès hors de chez soi (Tailscale)
1. Installer Tailscale sur le PC (`winget install Tailscale.Tailscale`) et sur le téléphone, même compte.
2. `python run.py --tailscale-only` : le serveur n'écoute que sur l'adresse Tailscale (100.x.x.x), invisible sur le Wi-Fi.
   Sans cette option, le serveur écoute aussi sur le Wi-Fi maison.
3. Option `--https` : certificat fourni par `tailscale cert` (MagicDNS et HTTPS à activer dans la console Tailscale).
   Le nom du PC apparaît alors dans les registres publics de certificats.
Le PC doit rester allumé et déverrouillé.

### Démarrage automatique
`powershell -ExecutionPolicy Bypass -File autostart.ps1` : Hover se lance sans fenêtre à l'ouverture de la session Windows (`-Remove` pour l'enlever).
Ce qu'il affichait va dans `hover.log` (contient le lien avec le jeton : ignoré par Git).

## Navigateur mobile
Edge s'ouvre **en arrière-plan** (aucune fenêtre sur le PC), avec un profil persistant `.browser_profile/` (cookies et sessions : ignoré par Git, à traiter comme un secret).
Chaque onglet est émulé téléphone (390x844, image x2) ou ordinateur ; 6 onglets maximum ; seules les adresses http(s) sont acceptées.
Raccourcis de l'accueil : `app/browser.py` (`DEFAULT_SHORTCUTS`) ou un fichier `shortcuts.json` à la racine :
```json
[{"name": "Mon site", "url": "exemple.fr", "mobile": true}]
```
`"mobile": false` ouvre la version ordinateur (utile pour WhatsApp Web, qui refuse les téléphones).
- `GET/POST /api/browser/tabs`, `DELETE /api/browser/tabs/{id}`, `POST .../go` (url), `POST .../nav` (back/forward/reload), `GET .../thumb`.
- WebSocket `/ws/browser/{id}?token=...&session=...` : même protocole d'entrée que le bureau (`click`, `scroll`, `key`, `text`) ; le serveur envoie `geometry`, `info` (titre, adresse) et des JPEG uniquement quand la page change.
- Espace disque : les images ne sont jamais écrites sur le disque. Edge s'arrête 30 s après la fermeture du dernier onglet
  (mémoire libérée) et son cache est supprimé ; cookies et connexions sont conservés. Edge ignore `--disk-cache-size` ici,
  donc pendant qu'un onglet est ouvert le cache peut grossir : ferme les onglets quand tu as fini.
- Limites : pas de son, vidéos saccadées, pas de presse-papiers partagé (utiliser la saisie de texte).

## Application Android (APK)
Un petit APK (WebView plein écran, sans barres) affiche la page servie par le PC : toute l'interface vit sur le PC, donc une mise à jour du
serveur est visible au prochain chargement, **sans refaire l'APK**. L'APK ne se refait que pour changer l'icône, le nom ou les permissions.
```powershell
python android\build.py 2          # compile et signe android\build\Hover.apk (argument : numéro de version, à augmenter à chaque nouvel APK)
```
Outils (hors projet) : JDK 17 + SDK Android 34 dans `%USERPROFILE%\Android` (voir `android/build.py`). La clé `android/hover.keystore` est générée au premier
build et ignorée par Git : **à sauvegarder**, sinon une nouvelle version ne s'installera plus par-dessus l'ancienne.
Installation : sur le téléphone, ouvrir `http://<ip du PC>:8000/app.apk` (autoriser l'installation d'applications inconnues pour le navigateur), puis
saisir au premier lancement le lien complet affiché par le serveur. Bouton « Changer l'adresse du PC » dans Paramètres.

## Tests
```powershell
$HOME\.venvs\hover\Scripts\python -m pytest -q
$HOME\.venvs\hover\Scripts\python tests\e2e_input.py $env:TEMP\rd   # manuel : prend souris/clavier ~5 s
$HOME\.venvs\hover\Scripts\python tests\bench_stream.py             # manuel : mesure les images/s sur une fenêtre animée
```

## API HTTP (en-têtes `x-token` et, si un PIN existe, `x-session`)
- `GET /api/status` (jeton seul) : `pin_required`, `unlocked`, `categories`.
- `POST /api/login` `{"pin": "1234"}` (jeton seul) : renvoie `{"session"}` ; 401 si faux, 429 si bloqué.
- `GET /api/windows` : fenêtres avec `category` (table modifiable dans `app/categories.py`).
- `GET /api/windows/{hwnd}/thumb` : miniature JPEG (204 si impossible : fenêtre réduite ou rendu noir).
- `POST /api/windows/{hwnd}/focus`.

## Protocole WebSocket `/ws/{hwnd}?token=...&session=...&max_width=1280&quality=70`
- Serveur -> client : JSON `{"type":"geometry","width","height"}` puis JPEG binaires ; `{"type":"closed"}`.
- Client -> serveur (x, y normalisés 0..1) : `click` (button, count), `down`, `up`, `move`, `scroll` (notches > 0 = haut), `key` (keys: ["ctrl","c"]), `text`.
- Mode Trackpad : `rmove` (dx, dy en pixels PC, borné à la fenêtre), `cclick` / `cdown` / `cup` (à la position du curseur), `cscroll`. Le serveur renvoie `{"type":"cursor","x","y"}` (0..1, `x` nul si hors fenêtre).

## Navigateur mobile en plein écran
Les onglets du navigateur s'ouvrent en plein écran : seule la page est visible, avec un petit bouton ☰ discret en bas à droite.
Un appui ouvre le menu : barre d'adresse et navigation (‹ › ⟳ ✕) en haut ; Accueil, Clavier, Touches et Réduire en bas.
« Réduire » rend l'interface complète, ⛶ revient au plein écran ; le choix est mémorisé. Le Bureau (fenêtres du PC) n'est pas concerné.

### Styles de l'application
Paramètres > « Style de l'application » : **Lévitation** (par défaut), **Machine**, **Affiche**, **Immersion**, **Volets** ou **Horizon**. Le choix est mémorisé sur le téléphone (`rd_skin`).
- `static/skins.js` : l'accueil de chaque style et le placement du menu de la bulle ; `static/skins.css` : couleurs, polices et formes (`[data-skin="…"]`).
- Ajouter un style : une entrée dans `SKINS`, une fonction dans `HOME`, ses règles CSS, et son nom dans la liste du premier script de `index.html`.
- Polices dans `static/fonts` (Google Fonts, licence OFL), servies par le PC.

### Ordre des fenêtres et vibrations
- Immersion (la fenêtre choisie colore tout l'écran, on glisse de côté), Volets (une tranche par fenêtre, ouverte sous le doigt ; le menu marche pareil) et Horizon (on tire les fenêtres vers soi ; dans « Son », le soleil règle la luminosité et la mer le volume) partagent les mêmes gestes : `glide()` dans `static/skins.js`. Appui long pour déplacer une fenêtre, comme en Lévitation. Seule la fenêtre mise en avant demande une grande miniature (`/thumb?big=1`).
- Lévitation : appui long (0,3 s) sur une fenêtre puis glisser, elle change de place dans la pile **et sur le PC** (`POST /api/windows/order`). Les réduites et les « toujours visibles » ne bougent pas.
- Vibrations réglables dans les Paramètres (Non, Douces, Fortes) : `buzz('tick' | 'click' | 'heavy')` dans `index.html`. L'application Android doit être en version 3 (permission `VIBRATE`).

### Charte graphique
Thème clair par défaut (cartes blanches, accent bleu, vert pour l'état connecté), thème sombre en option dans Paramètres ; toutes les couleurs
sont des variables CSS en tête de `static/index.html`. Écran PIN : état Tailscale et PC-Hôte, pied de page honnête (« chiffré de bout en bout »
seulement si l'adresse est celle de Tailscale). Accueil : latence mesurée, cartes avec aperçu, barre d'onglets Accueil / Trackpad / Clavier / Paramètres
(Trackpad et Clavier rouvrent la dernière fenêtre utilisée).

### Clavier du téléphone
Toucher un champ de saisie dans une page ouvre automatiquement le clavier du téléphone ; la frappe part directement (lettres, retours arrière,
corrections de l'auto-correction), sans bouton « Envoyer ». Le serveur surveille le focus de la page (message `input` : `on`) ;
le bouton « Clavier » du menu force l'ouverture ou la fermeture. La page `index.html` est servie avec `Cache-Control: no-cache`
pour que le téléphone ne garde jamais une ancienne version.

### Fluidité du navigateur mobile
Mesuré au défilement continu : **~38 images/s** (avant : ~15). Pendant le mouvement, on envoie les images rapides de Chromium
(définition réduite) ; 0,2 s après l'arrêt, une capture nette 780x1688 les remplace. Le défilement suit le doigt pixel par pixel
(message `scroll` avec `dy`), avec inertie. La page émulée prend la forme de la zone d'affichage (message `viewport` : `w`, `h`),
donc tout est visible sans défilement parasite. La barre d'état d'Android/Chrome ne peut être masquée que si le navigateur
accepte le plein écran (demandé à chaque appui) ; sinon, l'installation sur l'écran d'accueil (nécessite HTTPS) l'enlèvera.

## Performances du flux bureau
Jusqu'à 120 images/s (`app/video.py`) : capture par la carte graphique (`dxcam`), puis
- **calme** (lecture, frappe) : des JPEG nets ;
- **mouvement soutenu** (vidéo, défilement) : H.264 encodé par la carte NVIDIA (`h264_nvenc`), ou par le processeur (`libx264`) à défaut ;
- **0,2 s après l'arrêt** : un JPEG net remplace l'image vidéo.

Le téléphone accuse réception de chaque image ; en retard, il saute des images au lieu de prendre du délai.
Sur une fenêtre animée de 900x940 : environ 75 images/s et 2,4 Mbit/s en vidéo, contre 29,5 Mbit/s en JPEG (avant : 30 images/s au plus).
Le serveur écrit `[flux] fin : …` dans son journal à la fermeture d'une fenêtre, avec la cadence atteinte.

Les navigateurs réservent le décodeur vidéo aux adresses sûres (HTTPS ou locale). L'APK (version 2) ouvre donc la page par un relais
interne au téléphone, `http://127.0.0.1:18731` (`Relay.java`). Sans lui (Chrome en `http://`, APK version 1), le flux reste en JPEG.

## Applications installées et logos
L'onglet **Applications** de l'Accueil liste toutes les applications installées sur le PC (menu Démarrer : programmes classiques et applications
du Store), avec recherche et favoris (étoile). Un appui lance l'application et affiche sa fenêtre dès qu'elle apparaît ; si elle est déjà
ouverte, on affiche sa fenêtre sans la relancer. Seules les applications du catalogue peuvent être lancées (jamais une commande libre).
Les logos sont ceux que Windows affiche lui-même (icône du programme, ou logo déclaré par l'application du Store) : rien n'est deviné ni
téléchargé. Les fenêtres de l'App Switcher utilisent les mêmes logos. Cache des logos : `.icons_cache/` (quelques centaines de Ko, recréé tout seul).
API : `GET /api/apps`, `POST /api/apps/{id}/launch`, `POST /api/apps/{id}/favorite`, `GET /api/icons/{clé}.png`.

## Changer de PC (portable vers PC fixe)
Rien de lié à un PC précis n'est enregistré : le catalogue, les logos et l'état « en cours » sont relus sur le PC où tourne le serveur.
1. Sur le nouveau PC : installer Python 3.11, Tailscale (même compte que le téléphone) ; Edge est déjà là avec Windows.
2. Copier le dossier du projet **sans** `.venv`, `.token`, `.pin`, `.browser_profile`, `.icons_cache`, `.certs` (propres à chaque PC).
   Facultatif : copier `.favorites.json` (favoris, par nom) et `shortcuts.json` (raccourcis du navigateur mobile).
3. Créer l'environnement hors d'un chemin long (limite Windows de 260 caractères) :
   `python -m venv C:\Users\<nom>\.venvs\hover` puis `...\Scripts\python -m pip install -r requirements.txt`.
4. Lancer `...\Scripts\python run.py --tailscale-only` : un nouveau jeton est créé et le PIN est demandé.
5. Ouvrir sur le téléphone le **nouveau lien** affiché (adresse Tailscale du nouveau PC, nouveau jeton), puis arrêter l'ancien serveur.

## Fenêtres du PC sur le téléphone
- **Plein écran** (⛶ dans la barre, ou plein écran automatique si activé) : la fenêtre prend tout l'écran ; le bouton ☰ ouvre un menu flottant
  (Accueil, Trackpad, Adapter, Clavier, Touches, Réduire).
- **L'image tient entière** dans la zone d'affichage ; **pincement à deux doigts** pour zoomer (jusqu'à x4) et se déplacer.
- **Adapter** : la vraie fenêtre du PC prend la forme de l'écran du téléphone (`POST /api/windows/{hwnd}/fit`, corps `{"w","h"}`) pour que
  l'application passe en disposition mobile ; **Rétablir** la remet exactement comme avant (taille, position, agrandie ou non).
  L'ancienne position est gardée en mémoire du serveur (perdue au redémarrage).
- **Adaptation automatique** (Paramètres > Fenêtres du PC, activée par défaut) : à l'ouverture, la fenêtre prend la forme de l'écran ; en revenant
  à l'Accueil elle retrouve sa taille et sa place. Si on tourne le téléphone (vidéo en paysage), la fenêtre suit la nouvelle forme.
- **Pivoter** : pour une fenêtre qui refuse de rétrécir (Claude Desktop : 764 px minimum), l'écran du PC passe en portrait (`POST /api/display/rotate`),
  puis la fenêtre est réajustée. « Redresser » ou le retour à l'Accueil remet l'écran et la fenêtre comme avant. Le changement est temporaire
  (jamais écrit dans le registre). Sécurités : l'orientation d'origine est écrite dans `.rotation.json` (l'écran est remis au prochain démarrage
  du serveur si la connexion a coupé en pleine rotation) et le raccourci **Ctrl+Alt+Maj+R** sur le PC remet l'écran à l'horizontale à tout moment.
  Dépend du pilote graphique (testé sur ce portable : 1920×1080 vers 1080×1920).
- **Souris** : le curseur du PC n'est dessiné qu'en mode Trackpad ; en mode tactile on touche directement l'image.
- **Clavier automatique** : un appui dans un champ de texte ouvre le clavier du téléphone et la frappe part directement. Le serveur lit le
  champ actif avec UI Automation (`app/uia.py`, dépendance `comtypes`), message WebSocket `input`. Les applications qui dessinent leur propre
  interface (jeux…) ne signalent pas leurs champs : le bouton Clavier reste disponible.

## Limites connues
- La fenêtre est capturée à l'écran : elle est mise au premier plan, et un PC verrouillé ne peut pas être piloté.
- Les applis lancées en administrateur ignorent les entrées (lancer le serveur en administrateur).
- HTTP en clair : à n'utiliser que sur un réseau de confiance, en attendant Tailscale.
