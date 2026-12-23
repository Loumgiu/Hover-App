<p align="center"><img src="docs/images/hover.png" width="100%" alt="Hover : les fenêtres de ton PC Windows sur ton téléphone Android"></p>

<p align="center"><a href="https://github.com/Loumgiu/Hover-App/releases/latest/download/Hover-Setup.exe"><img src="docs/images/telecharger.svg" width="380" alt="Télécharger Hover pour Windows"></a></p>

<p align="center">Android 11 ou plus récent · Sans publicité · Sans compte Hover · <a href="https://github.com/Loumgiu/Hover-App/releases/latest">Notes de version et empreinte</a></p>

## Ton PC, fenêtre par fenêtre

Pas de bureau minuscule à zoomer : tu choisis une fenêtre, elle s'adapte à ton écran et tu l'utilises au doigt.

<p align="center"><img src="docs/images/fenetre.png" width="760" alt="Une fenêtre du PC ouverte sur le téléphone, tenu couché"></p>

- Ouvrir, fermer et réorganiser les fenêtres, ou lancer une application
- Toucher, faire défiler, zoomer à deux doigts et écrire avec le clavier du téléphone
- Regarder une vidéo du PC, avec le son sur le téléphone
- Régler le volume et la luminosité du PC
- Voir tout le bureau quand tu en as besoin

## Six styles, au choix

Ils changent toute l'interface, pas seulement les couleurs.

<table align="center">
<tr><td align="center"><img src="docs/images/levitation.png" width="250" alt="Style Lévitation"><br><b>Lévitation</b></td><td align="center"><img src="docs/images/machine.png" width="250" alt="Style Machine"><br><b>Machine</b></td><td align="center"><img src="docs/images/affiche.png" width="250" alt="Style Affiche"><br><b>Affiche</b></td></tr>
<tr><td align="center"><img src="docs/images/immersion.png" width="250" alt="Style Immersion"><br><b>Immersion</b></td><td align="center"><img src="docs/images/volets.png" width="250" alt="Style Volets"><br><b>Volets</b></td><td align="center"><img src="docs/images/horizon.png" width="250" alt="Style Horizon"><br><b>Horizon</b></td></tr>
</table>

## Plusieurs PC

<table align="center"><tr><td width="300"><img src="docs/images/mes-pc.png" width="280" alt="La liste Mes PC avec un PC en ligne et un PC éteint"></td><td>

Ajoute ton fixe et ton portable, puis passe de l'un à l'autre. « Mes PC » prend le style que tu as choisi, et te dit lequel est allumé.

</td></tr></table>

## Installer en trois étapes

1. **Sur le PC :** télécharge `Hover-Setup.exe` avec le bouton ci-dessus et lance-le.
2. **Sur le PC :** dans la fenêtre Hover, clique sur « Associer un téléphone ». Un QR code s'affiche.
3. **Sur le téléphone :** scanne-le, appuie sur « Installer Hover », puis sur « Ouvrir ». Accepte ton PC, et c'est prêt.

<p align="center"><img src="docs/images/associer.png" width="340" alt="La fenêtre Hover du PC affiche un QR code à scanner"></p>

### Deux avertissements normaux

- **Windows : « Windows a protégé votre ordinateur », éditeur inconnu.** L'installateur n'est pas signé, car un certificat est payant. Si tu l'as bien téléchargé ici, choisis « Informations complémentaires », puis « Exécuter quand même ». Tu peux d'abord comparer son empreinte SHA-256 avec celle de la page [Releases](https://github.com/Loumgiu/Hover-App/releases/latest).
- **Android : installation depuis une source inconnue.** L'application ne vient pas du Play Store : c'est ton propre PC qui l'envoie à ton téléphone. Android te demande donc une autorisation.

## En dehors de chez toi (4G, 5G, autre Wi-Fi)

Hover utilise [Tailscale](https://tailscale.com), un service indépendant qui relie ton téléphone et ton PC par un lien privé et chiffré, sans rien ouvrir sur ta box. Il est gratuit pour un usage personnel et demande un compte. L'installateur propose de l'ajouter, et la fenêtre Hover te guide ensuite.

Sans Tailscale, Hover marche sur le même Wi-Fi que le PC. L'application chiffre alors elle-même la liaison et refuse toute machine qui n'est pas ton PC. Un navigateur sans l'application ne peut se connecter que par Tailscale.

## Sécurité

Hover donne le contrôle de ton PC : installe-le seulement sur tes propres machines.

- Chaque téléphone a sa propre clé, créée dans sa puce de sécurité. Elle sert après ton empreinte ou le code du téléphone.
- Le QR code est valable 10 minutes et une seule fois. Il porte aussi l'empreinte de ton PC, que l'application retient pour chiffrer la liaison.
- Tu peux retirer un téléphone à tout moment depuis la fenêtre Hover : son accès est coupé aussitôt.
- Le téléchargement de l'application depuis le PC n'est pas chiffré en Wi-Fi : fais la première installation sur un réseau de confiance.
- Les mises à jour du PC viennent des publications GitHub de ce dépôt, vérifiées par leur empreinte SHA-256, sans signature distincte.
- Hover n'a pas de serveur : rien n'est envoyé à ses auteurs.

## Limites

- Le PC doit être allumé, avec ta session ouverte et déverrouillée.
- Les applications lancées en tant qu'administrateur ne réagissent pas aux commandes du téléphone.
- Il n'y a pas d'application pour iPhone.

## Mettre à jour ou désinstaller

Pour mettre à jour, télécharge la nouvelle version et lance-la : tes téléphones restent associés. Quand la version annonce une nouvelle application Android, ouvre sur le téléphone `http://adresse-de-ton-PC:8000/app.apk` et installe-la par-dessus l'ancienne, sans la désinstaller. Pour désinstaller, passe par Paramètres > Applications dans Windows.

## Pour les développeurs

Le serveur est en Python (FastAPI), l'interface en HTML et JavaScript, l'application Android en Java. Tout est expliqué dans [docs/TECHNIQUE.md](docs/TECHNIQUE.md).

## Licence

Hover est distribué sous licence [GPL v3](LICENSE) : tu peux l'utiliser, le modifier et le partager, à condition de garder la même licence et de fournir le code. Il est fourni sans garantie. Les composants d'autres auteurs sont listés dans [LICENCES-TIERCES.md](LICENCES-TIERCES.md).
