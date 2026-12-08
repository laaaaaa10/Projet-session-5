# ESA — livraison finale du 8 décembre 2026

Intégration, installation et finalisation : **Sedrick Noiseux**.
T06 IR et feu : **William MacDonald**. Moteurs Haut : **Javier Bolduc**.
Les autres auteurs et leurs commentaires restent dans les modules d'origine.
Base Git : `dc49afb6e6322f0864fcf0b7b7baa1ad53224ece`, branche `integration-moteurs-reels`.

## Comportement livré

- Le Pi ouvre l'accueil en plein écran au démarrage du bureau. Aucun menu
  Opérateur, raccourci F12 ni bouton ARRÊT superposé sur cet écran client.
- Moteurs sur CAN réel, rampe IR réelle, feu vert/rouge géré par le STM32 Haut.
  L'IR commande les passages du dépôt et du retrait ; plus de confirmations
  manuelles « franchissement », « arrivée » ou « voiture retirée ».
- Sur le PC, **Diagnostic → Initialiser les moteurs** demande une confirmation.
  La borne vérifie la rampe libre et ferme automatiquement la barrière, puis
  référence les moteurs. Aucun bouton séparé de fermeture n'est nécessaire.
  La fermeture précède le Home car c'est une condition de son interverrouillage.
- Après initialisation : **Réinitialiser**, puis **Remettre en service** sur le PC.
  Le parking gère ensuite chaque parcours sans intervention opérateur.
- L'arrêt PC et les arrêts automatiques CAN/IR restent actifs. Aucun mouvement
  de référencement au boot, aucune transaction interrompue rejouée automatiquement.

L'autonomie du parcours ne fournit pas un capteur de position qui n'existe pas :
rotation par comptage de pas, bras par durée et barrière par durée restent des
positions estimées. Le premier référencement exige de confirmer fourche vide,
rotation alignée à 0 et trajet dégagé. Après perte de pas, corriger l'alignement
avant de référencer ; le logiciel ne peut pas le mesurer à la place du matériel.

## Mettre à jour le dépôt sur le PC de Sedrick

Fermer les applications ESA avant la mise à jour. Télécharger l'archive dans
`~/Downloads`, puis, **sur le PC** :

```bash
unzip -o ~/Downloads/ESA_finale.zip -d ~/Downloads &&
python3 ~/Downloads/ESA_finale/appliquer.py ~/Projects/Projet-session-5-essai-peripheriques &&
cd ~/Projects/Projet-session-5-essai-peripheriques &&
bash installer-final-pc.sh
```

`appliquer.py` reconnaît la base et les archives de rampe déjà livrées, sauvegarde
les fichiers remplacés dans le répertoire Git et refuse les modifications locales
inconnues avant toute écriture. Il retire le diagnostic SCAN-RAMPE s'il est présent.
Il ne modifie ni `parking_high.c`, ni `stepper_motor.c`, ni `barriere.py` : les
calibrations locales sont conservées. `--verifier` permet une lecture seule.
Il n'efface pas les données et ne fait ni commit ni push.

L'archive contient également `projet/`, le dépôt source complet de cette livraison.
**Sur une installation existante, utiliser `appliquer.py`**, pas une copie de
`projet/` par-dessus les réglages locaux. Le patch unifié part de dc49afb6 ; il ne
remplace pas l'installateur pour une ancienne version de diagnostic.

Le Haut avec le firmware MB1 qui vient de réussir l'essai reste en place : **pas
de nouveau flash nécessaire pour l'écran final et l'installation PC/Pi**.
Si le scanner est encore flashé sur une autre carte, il faut en revanche reconstruire
`prog/stm32_haut` dans CubeIDE et flasher le firmware normal. Les sources finales
incluent `porteuse_rampe.c`. Aucun binaire ARM n'est fourni.

## Envoyer la version par Git

L'archive fournit `preparer-commit.sh` : elle ne met en index que les chemins de
cette livraison, y compris les éventuels fichiers de diagnostic retirés. Elle
refuse un index qui contient déjà d'autres changements. **Sur le PC** :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
bash ~/Downloads/ESA_finale/preparer-commit.sh "$PWD" &&
git diff --cached --stat &&
git commit -m "Version finale ESA de Sedrick : rampe réelle, écran client et installation" &&
git push origin integration-moteurs-reels
```

Les réglages moteurs modifiés localement ne sont pas inclus automatiquement dans
ce commit. Aucun push n'a été effectué par l'assistant.

## Installer sur le Raspberry Pi

Fermer la borne avec **Échap** au clavier. Utiliser le bureau du Pi, session
`etudiant`, sans lancer tout le script avec sudo. **Sur le Pi**, après le push :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git fetch origin &&
git switch integration-moteurs-reels &&
git pull --ff-only &&
bash installer-final-pi.sh
```

L'installation complète prépare les dépendances, le service CAN à 500 kbit/s,
les groupes matériels, l'ouverture de session graphique et un unique autostart ESA.
Elle ne modifie pas l'overlay/oscillateur CAN ni la configuration Wi-Fi déjà validée.
Elle ne lance pas l'application et ne commande aucun moteur.

Pour les mises à jour suivantes sur ce Pi déjà installé, utiliser :

```bash
bash installer-final-pi.sh --mise-a-jour
```

Sans Git, on peut télécharger l'archive aussi sur le Pi et exécuter son
`appliquer.py` sur le dépôt existant avant ce même installateur.

Lancement immédiat depuis le bureau du Pi :

```bash
~/.local/share/esa/demarrer-borne.sh
```

La même application démarre automatiquement après redémarrage du Pi. Le lanceur
empêche deux instances. Ne plus exécuter le scanner ni une boucle de heartbeat
`cansend` en même temps que la borne.

## Supervision PC et mise en service

Le raccourci **ESA — Supervision** est installé. On peut aussi lancer :

```bash
~/.local/share/esa/demarrer-supervision.sh
```

Le PC utilise le broker/préfixe déjà prévus par le lanceur `esa` et respecte les
variables `ESA_MQTT_HOTE`, `ESA_MQTT_PORT`, `ESA_MQTT_PREFIXE` et `ESA_JOURNAL_PC`.
Le Pi conserve `~/.config/esa/pi-mqtt.json`. Les deux doivent viser le même broker
et le même préfixe. L'installateur PC ne crée pas de nouveau broker.

1. Attendre **données à jour** sur le PC. Le Pi démarre verrouillé tant que les
   références ne sont pas établies.
2. **Diagnostic → Initialiser les moteurs**. Confirmer fourche vide, rampe et
   trajet libres, rotation alignée à 0. La barrière se ferme automatiquement ;
   le référencement attend sa fin estimée, les accords `051`/`053` et les états
   moteur confirmés. La progression et un éventuel refus sont affichés.
3. Quand l'initialisation est terminée, cliquer **Réinitialiser**, puis
   **Remettre en service**. « Réinitialiser » n'émet aucun nouveau Home.

Une confirmation ne peut pas être rejouée après redémarrage. Les commandes sont
journalisées avant action, liées à la session du Pi et à une autorisation de dix
secondes. Les doublons MQTT renvoient le résultat enregistré, sans second mouvement.
Une rampe occupée/invalide/périmée, un arrêt, un défaut ou une transaction en cours
bloquent l'initialisation. Il n'y a pas de reprise automatique sur retour du CAN.

## Parcours client autonome

**Dépôt :** placer la voiture à l'entrée, utiliser Déposer → badge → place → billet.
Attendre que la fourche soit prête et la barrière ouverte, puis avancer la voiture.
Le passage IR déclenche la fermeture de barrière et la prise ; le capteur de place
confirme le stationnement avant le début de facturation.

**Retrait :** saisir/scanner le billet, confirmer et payer. Attendre la restitution
et la fin du retour mécanique avant de retirer la voiture. L'IR confirme l'arrivée
et le départ. Aucun bouton opérateur n'intervient dans ce parcours.

## Conservation des données et dépannage

Les comptes, paiements, billets, stationnements et journaux restent dans
`~/.local/share/esa/borne-sans-moteurs/`. Ce nom historique est conservé. MQTT
transporte les informations vers le PC ; il ne remplace pas le journal durable du
Pi. Aucun reset de données n'est inclus dans l'installation finale.

Les essais/journaux se trouvent dans `~/esa-essais/`. Le logiciel installé est une
version copiée sous `~/.local/share/esa/versions/`, sélectionnée par le lien
`~/.local/share/esa/application`. L'ancien code reste disponible ; les données ne
sont pas intégrées à ces versions. Une interruption mécanique reste à résoudre
explicitement, sans clôture de paiement ou libération de place inventée.

## Validation et sources

Voir [VALIDATION_FINALE.md](VALIDATION_FINALE.md) pour les tests exécutés et leurs
limites. L'essai matériel fourni par Sedrick confirme les états valides `311` et
les transitions `310` sur MB1. Le parcours complet de cette livraison a été vérifié
avec Qt et MQTT réels, mais des moteurs, capteurs et interfaces I2C simulés.

- [Raccordement de la rampe et preuve CAN](prog/rpi/INTEGRATION_RAMPE_REELLE.md).
- [T06 de William, ef8fb6c](https://github.com/laaaaaa10/Projet-session-5/tree/ef8fb6c970d578f76be5a2ffc1aa0c3def843735/prog/stm32_bas).
- [Initialisation PC](prog/rpi/application/initialisation_moteurs_t13.py),
  [sécurité moteurs](prog/rpi/application/securite_moteurs.py),
  [installation Pi](prog/rpi/outils/installer_final_pi.py),
  [installation PC](prog/pc/installer_final.py).
