# Borne ESA avec moteurs CAN

> **Document historique du profil d'essai avec rampe opérateur.** Pour la livraison
> finale, utiliser [VERSION_FINALE.md](VERSION_FINALE.md). Le firmware final n'effectue
> plus de Home au boot. La rampe est réelle et l'initialisation passe par le PC.

Adaptation et intégration : **Sedrick Noiseux**, 3 décembre 2026.
Pilotage STM32 Haut : **Javier Bolduc**. Les auteurs des modules existants sont conservés.

Cette version raccorde les moteurs à l'écran principal : dépôt, paiement et retrait.
Les comptes, billets et stationnements restent dans le même dossier durable que la
version sans moteurs. La configuration MQTT et le réglage Wi-Fi sont conservés.

## Installer sur le Pi

Le firmware Haut de référence est celui de Javier, commit `4f8b448` (3 décembre, 14 h 20).
Son code et ses modifications T03/T11 sont intégrés dans cette branche.
Cette mise à jour concerne l'application Pi ; elle ne flashe aucun STM32.
La version Borne avec l'intégration de Sedrick et les IR/DEL Bas de Will restent utilisés.

Fermer la borne et arrêter avec **Ctrl+C la boucle manuelle de heartbeat `cansend`**
utilisée pendant les essais moteurs. Le Pi applicatif doit être l'unique émetteur `040`.
Un heartbeat `040` provenant d'un autre processus bloque le profil réel.

Après avoir envoyé la branche `integration-moteurs-reels` sur GitHub depuis le PC :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques
git fetch origin
git switch integration-moteurs-reels
git pull --ff-only
bash installer-pi.sh --moteurs-reels
```

L'installateur conserve les données et choisit le profil moteurs pour le démarrage.
Il ne lance pas de mouvement et ne redémarre pas le Pi.

Essai immédiat, depuis le bureau du Pi :

```bash
~/.local/share/esa/demarrer-borne.sh --operateur
```

Pour vérifier ensuite le lancement automatique :

```bash
sudo reboot
```

Le lanceur reste unique : il empêche deux instances de la borne pour le même utilisateur.
Les données restent dans `~/.local/share/esa/borne-sans-moteurs/` : le nom historique
est conservé pour éviter toute nouvelle base de comptes ou perte de stationnements.
La cible historique du journal T13 est également conservée ; le diagnostic annonce
explicitement le mode moteurs réels.

## Préparer les moteurs dans l'application

L'application Pi n'émet aucun ordre de mouvement au lancement et se verrouille
tant que ses références ne sont pas confirmées. Le STM32 de Javier effectue,
indépendamment, un **Home automatique à sa mise sous tension ou son reset** :
plateau aligné sur 0, fourche vide et trajet libre avant d'alimenter la carte.

La branche conserve son arrêt CAN de sécurité à l'initialisation et à la fermeture
de l'application. Cet arrêt invalide les références du Haut, même si son Home de
démarrage était terminé. Il faut donc toujours suivre l'intervention locale ci-dessous.
La conservation des références au repos décrite dans le README de Javier concerne
la seule perte du heartbeat Pi, sans arrêt CAN explicite.

1. Ouvrir **Opérateur / moteurs** (ou F12), puis **Fermer la barrière**. Attendre sa fermeture et la vérifier visuellement.
2. Confirmer **Rampe libre**.
3. Vérifier que le plateau est réellement orienté sur **0**, que la fourche est vide et que le trajet est libre. Le STM32 doit annoncer rotation 0. Après perte de position ou redémarrage à une autre orientation, réaligner puis réinitialiser le STM32 Haut.
4. Choisir **Référencer les moteurs**, puis confirmer. Si le Haut n'est pas référencé, il rétracte le bras et prend son origine verticale ; sinon il confirme sans bouger. Attendre **Références CAN confirmées**.
5. Sur le PC de supervision : **Réinitialiser**, puis **Remettre en service**.

La commande CAN `050` du firmware actuel peut lancer un Home. Elle est donc réservée
au référencement local explicitement demandé. Le bouton PC **Réinitialiser** n'envoie
aucun mouvement : il acquitte l'intervention locale déjà terminée.

Le référencement exige l'accord Haut `051` et Borne `053`, puis des lectures moteur
postérieures : niveau 0, référence verticale 2, rotation 0, bras rétracté. Un simple
accord `051` ne suffit pas. Le Bas est surveillé par `042` ; aucun `052` fictif n'est ajouté
à son ancien firmware.

## Faire le parcours complet

Les capteurs des **14 places restent réels**. Ne plus déplacer la voiture à la main
dans sa place pour aider la séquence : le moteur s'en charge, puis le capteur confirme.
Seule la rampe utilise les confirmations opérateur demandées pour ces essais.

**Dépôt**

1. Placer la voiture devant la barrière et sélectionner **Voiture devant barrière**.
2. Utiliser l'écran normal : Déposer, badge, place, confirmation, billet reçu.
3. L'écran affiche **Préparation de l'ascenseur** : T11 vérifie les positions et déploie
   la fourche au niveau 0, barrière fermée. La barrière s'ouvre seulement après la fin CAN.
4. Avancer la voiture sur la fourche, puis sélectionner **Franchissement effectué**.
   L'application attend la fermeture estimée de la barrière, puis T11 soulève la voiture,
   la range et revient au niveau 0 / rotation 0.
   La facturation commence lorsque le capteur réel confirme la présence dans la place.

**Retrait**

1. Utiliser l'écran normal : scanner/saisir le billet, confirmer, payer par badge.
2. T12 prend la voiture, vérifie que le capteur de place est libre, revient au niveau 1,
   tourne vers 0, restitue la voiture, rétracte le bras et redescend au niveau 0.
3. Dès que la voiture est réellement arrivée à la sortie, choisir **Voiture arrivée en sortie**.
   Cette confirmation peut aussi attendre la fin du retour : elle n'expire plus après 30 secondes.
4. Après la fin du retour mécanique, retirer la voiture et choisir **Voiture retirée**.
   La clôture et la libération logique de la place se font alors une seule fois.

Le panneau opérateur reste visible après les confirmations de sortie et affiche les
refus éventuels, le motif mécanique du blocage et la prochaine action attendue.
Choisir **Retour à la borne** pour le refermer. Le bouton rouge **ARRÊT**
reste accessible sans ouvrir ce panneau ; il demande l'arrêt CAN, puis verrouille le service.

## Délais et blocages

| Contrôle | Valeur / comportement |
| --- | --- |
| Acceptation moteur | 500 ms |
| Fin de chaque mouvement | 90 s ; maximum observé à ce jour : 42,55 s |
| Référencement complet | 180 s ; accords `051` / `053` exigés dans la première seconde |
| Entrée et dépôt complets | 600 s ; délais individuels conservés |
| Confirmation IR de la place | 30 s après l'étape correspondante |
| Arrivée en sortie, profil opérateur | Attente de confirmation explicite, sans échéance humaine ; aucun nouveau mouvement après le retour |
| Arrivée en sortie, autres profils avec IR | Délai IR conservé |
| Heartbeats STM32 Haut / Bas / Borne | Compteurs progressifs, absence ≥ 1,5 s : arrêt verrouillé |
| Lectures périodiques moteurs | Un axe toutes les 200 ms ; données périmées après 1,5 s |
| Heartbeat Pi | Toutes les 500 ms depuis la boucle GUI, tant que le travailleur progresse |
| Séquences de mouvement | 1 à 254, sans réemploi dans le processus ; 0 réservé aux lectures |

Un refus, une mauvaise position finale, une réponse tardive, une perte CAN ou un arrêt
empêche la commande suivante. Aucun ordre moteur n'est réessayé automatiquement.
Un retour de communication ne réarme pas la mécanique. Un ACK répété ne prolonge pas le délai.

Une opération interrompue, un paiement incertain ou un journal incomplet reste bloqué
après redémarrage. **Réinitialiser ne rejoue ni paiement ni déplacement**, et ne résout
pas une transaction interrompue. Ne pas effacer les bases pour contourner ce blocage.
Le cas particulier de l'ancien délai de sortie opérateur est traité, application
fermée et voiture retirée, par l'outil décrit dans [CORRECTIF_RETRAIT_OPERATEUR.md](CORRECTIF_RETRAIT_OPERATEUR.md).
Quand le budget restant ne permet plus une opération complète, les nouvelles admissions
sont bloquées avant paiement. Fermer la borne puis la relancer avec un nouveau référencement ;
aucun bouclage automatique du compteur mécanique.

## Ce qui est vérifié et ce qui reste à tester

- **Développé et raccordé** : transport moteur CAN, T11/T12, surveillance des trois cartes,
  référencement local, confirmations de rampe, installation au démarrage, données conservées.
- **Tests logiciels** : écran Qt, vrai broker MQTT local, double explicite de firmware/I2C ;
  dépôt → redémarrage avec stationnement conservé → paiement → retrait, ordre des commandes,
  absence de mouvement au démarrage, ACK/fin/refus, pertes de surveillance, mise à jour du lanceur.
- **Code C testé sur PC** : `parking_high.c` et `parking_high_can.c` compilés avec leurs
  vrais en-têtes et des périphériques doubles ; Home, dépôts 1/10/14, retrait 10,
  réarmement sans mouvement si déjà référencé, pertes Pi et arrêt pendant rotation.
  Ce contrôle ne compile pas une image ARM et ne remplace pas les essais sur STM32.
- **Déjà observé sur votre matériel avant cette intégration** : élévation 0→1, 1→2 et 2→0
  avec arrêt aux niveaux prévus ; périphériques, capteurs des places, barrière et impression.
- **Observé avec l'application moteurs initiale** : dépôt à la place 5 réussi ;
  retrait avec voiture déposée à la sortie, puis blocage logiciel. Le journal du billet
  457234 confirme « Présence IR de sortie non confirmée » : le délai de 30 s de l'app
  visait une confirmation opérateur. La clôture de ce retrait n'a pas réussi.
- **À valider sur la maquette après correctif** : retour mécanique complet, confirmations
  opérateur et clôture unique du retrait. Les tests logiciels ne valident pas l'alignement
  physique, la tenue de la prise ou la position réelle du bras.

Les positions du bras sont **estimées par durée**, et la rotation par **comptage de pas**
après alignement manuel. Les réponses CAN ne constituent pas une mesure physique absolue.
La rampe est déclarée par l'opérateur : aucun capteur ni événement physique de rampe n'est inventé.
Ses confirmations sont adaptées localement aux interfaces T03/T12, jamais envoyées comme `310/311` sur CAN.

## Revenir à la version sans moteurs

Fermer la borne, puis depuis la racine du dépôt :

```bash
bash installer-pi.sh --sans-moteurs
```

Cette commande conserve également les données. Réinstaller sans option conserve le dernier
profil choisi. L'ancien lanceur `./esa-borne` reste disponible pour le profil sans moteurs.

## Sources techniques

- [Contexte et séquences de Javier](https://github.com/laaaaaa10/Projet-session-5/blob/4f8b448/prog/stm32_haut/README.md) : répartition Pi/STM32, fourche avant barrière, sortie au niveau 1, Home automatique.
- [Firmware CAN de Javier](https://github.com/laaaaaa10/Projet-session-5/blob/4f8b448/prog/stm32_haut/Core/Src/parking_high_can.c) : actions `100/110/120`, réponses `200/210/220`, fonctionnement du `050`.
- [Mouvements et Home de Javier](https://github.com/laaaaaa10/Projet-session-5/blob/4f8b448/prog/stm32_haut/Core/Src/parking_high.c) : hauteurs selon la charge, bras et rotation estimés. Les anciennes fonctions de banc Store/Retrieve sont retirées.
- Protocole CAN ESA v1.6 fourni au projet : formats, séparation acceptation/fin, heartbeat 500 ms et surveillance 1,5 s. Aucun nouvel identifiant CAN ajouté.
- Relevés matériels transmis par Sedrick : B4 `97.372441 → 122.032646` (24,66 s), B5 `207.359450 → 249.911591` (42,55 s), B6 `400.258487 → 442.578212` (42,32 s).
- Implémentation Pi : `prog/rpi/application/can_moteurs.py`, `securite_moteurs.py`, `retrait_moteurs.py`, `prog/rpi/outils/borne_moteurs.py`.
- Essais : `prog/tests/test_moteurs_reels.py`, `test_borne_moteurs.py`, `test_installation_borne.py`.
