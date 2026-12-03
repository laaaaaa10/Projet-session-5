# Billet papier T05 et retrait T04/T12/T13

Ce banc ajoute l'imprimante réelle au banc MQTT existant. Le vrai numéro créé
par T04 est envoyé par le gestionnaire T05 existant au STM32 Borne. La vraie
page T05 l'affiche, puis le même numéro sert à demander le retrait T12.

## Ce qui est validé et ce qui reste simulé

| Élément | Développé | Essais logiciels | Essais matériels | Raccordement |
| --- | --- | --- | --- | --- |
| T05 individuel, Pi → CAN → Borne → UART | Code d'Edwin réutilisé | 10 tests T05 réussis | L'opérateur indique que le test individuel fonctionne après chargement du firmware T05 | Déjà appelé par T01 dans le parcours de dépôt |
| Impression du vrai billet T04 depuis ce banc | Ajout de deux fichiers, sans modification des modules partenaires | 16 tests réussis avec imprimante simulée et Mosquitto local | Nouveau parcours à essayer | Banc distinct ; dépôt initial simulé |
| Écran / RFID / paiement T04 | Modules existants | Réutilisés | Validés dans le banc financier précédent | Données de test isolées |
| T13 mise hors service différée après paiement | Raccord existant | Réutilisé et testé | Trace Pi fournie le 2 décembre : attente du départ, clôture unique, retour HORS_SERVICE | Banc MQTT ; aucun mouvement réel validé |
| Mécanique T11/T12, IR, barrière, sécurité | Machines existantes | Simulation explicite | Pas validés par cet essai | CAN mécanique virtuel |

Le firmware T05 utilisé doit être celui de `prog/stm32_borne`, avec l'imprimante
alimentée et raccordée au STM32 Borne par UART. Aucun accès USB direct depuis le
Pi n'est ajouté. Aucun fichier du firmware, de T01, T03, T04 ou T05 n'est modifié.

La branche part de `main` à `38624a0` et reprend le banc MQTT à `382066d`.
Le changement récent `SIMULATION=False` du lancement normal est conservé.
**Ce banc construit explicitement ses services mécaniques en simulation.**

## Limites du raccord

- Le dépôt initial est toujours injecté place 10. L'impression du billet ne
  constitue pas la preuve d'un dépôt physique. Le bouton « Déposer » reste bloqué.
- Le port imprimante est un `ServiceCAN` distinct du canal virtuel de simulation,
  utilisé uniquement par T05 dans ce banc mixte. Sa vue n'autorise à l'émission
  que `0x360` et `0x361`, et à la réception que `0x230`. Il n'existe aucun pont
  entre le bus mécanique simulé et ce port. T11/T12 ne reçoivent jamais ce port.
- La garde originale qui interdit d'ouvrir d'autres bus physiques reste active.
  Le seul port matériel autorisé est ouvert explicitement par le nouveau banc,
  avant cette garde, puis refermé à la sortie. Aucun heartbeat RPi ni ordre
  moteur, IR, éclairage ou barrière n'y est envoyé.
- Le résultat CAN `1` signifie « données validées », le résultat `2` signifie
  **« envoyé sur UART »**. Il faut observer le papier pour confirmer l'impression.
  « J'ai reçu mon billet » reste une confirmation de l'opérateur.
- Le firmware T05 annonce un tarif fixe de **10 centimes/minute**. Le protocole
  actuel ne transporte pas le tarif : le raccord refuse donc une transaction
  T04 avec un autre tarif. La date de création et la place viennent de T04 ;
  une réimpression garde ces données. Ne pas présenter le prix fixe du firmware
  comme une gestion complète de tous les tarifs T04.
- Répéter `imprimer`, ou reconnecter MQTT, ne réimprime pas. Le bouton T05
  « Réimprimer » est une action explicite et produit une nouvelle séquence,
  avec le même billet T04. Aucune répétition automatique d'une impression incertaine.
- Sans réponse d'impression, le numéro reste affiché. Il peut être noté pour
  essayer le retrait ; cette solution ne valide pas l'imprimante.
- La clôture T04 ne libère toujours pas le modèle partagé des places. Cette
  limite, le passage T03/billet/barrière/T11 et le démarrage automatique du Pi
  restent à traiter pour l'application définitive.

## Transfert Git — PC puis Pi

Télécharger `ESA_T12_IMPRIMANTE.bundle` dans `~/Downloads` sur le **PC**.
Les répertoires et la branche ci-dessous doivent être neufs ; conserver les
worktrees et changements locaux existants.

**PC :**

```bash
cd ~/Projects/Projet-session-5 &&
git fetch origin &&
git fetch ~/Downloads/ESA_T12_IMPRIMANTE.bundle integration-t12-t05-imprimante &&
git worktree add -b integration-t12-t05-imprimante ../Projet-session-5-essai-imprimante FETCH_HEAD &&
git -C ../Projet-session-5-essai-imprimante push -u origin integration-t12-t05-imprimante
```

**Raspberry Pi :**

```bash
cd ~/Projects/Projet-session-5 &&
git fetch origin &&
git worktree add --detach ../Projet-session-5-essai-imprimante origin/integration-t12-t05-imprimante
```

Pour les PR : fusionner d'abord `integration-t12-t13-paiement`, puis examiner
`integration-t12-t05-imprimante`. La nouvelle branche contient déjà le banc MQTT
pour permettre les essais sans attendre ces fusions.

## Essai individuel déjà disponible

Après chargement du firmware T05 dans le STM32 Borne, depuis le **Pi**, ancien
banc fermé :

```bash
cd ~/Projects/Projet-session-5-essai-imprimante &&
~/.venvs/esa-t13/bin/python -B prog/rpi/essais/essai_gestion_billets.py 123456 10
```

Vérifier un billet lisible portant `123456`, place `E2.3`, avec date, tarif et
code-barres. Ici `123456` est un simple numéro de test, sans transaction T04.
Le script suit la réponse UART ; il ne mesure pas le papier et ne commande pas
les moteurs du stationnement.

## Essai intégré — vrai numéro T04

Fermer l'ancien banc et les autres processus Pi utilisant le lecteur RFID ou
le même préfixe MQTT. Conserver un seul émetteur de demandes d'impression.
L'imprimante et le firmware T05 doivent être prêts ; aucun repli simulé n'est
activé si `can0` ou le STM32 ne répond pas.

**Raspberry Pi, lancement par SSH vers l'écran local :**

```bash
cd ~/Projects/Projet-session-5-essai-imprimante &&
XDG_RUNTIME_DIR=/run/user/1000 \
WAYLAND_DISPLAY=wayland-0 \
QT_QPA_PLATFORM=wayland \
ESA_MQTT_HOTE=10.50.86.13 \
ESA_MQTT_PORT=1883 \
ESA_MQTT_PREFIXE=esa/Equipe_1 \
ESA_MQTT_TLS=0 \
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_paiement_imprimante.py \
  --imprimante-reelle --rfid-reel
```

**PC, si la console n'est pas déjà ouverte :**

```bash
cd ~/Projects/Projet-session-5-essai-imprimante &&
mkdir -p ~/esa-essais &&
ESA_JOURNAL_PC="$HOME/esa-essais/t13-paiement-mqtt.sqlite3" ./esa
```

1. PC : **Remettre en service**, puis attendre `EN_SERVICE` sur le Pi.
2. Dans le terminal du banc Pi, taper **`imprimer`**, puis Entrée. La page T05
   s'ouvre sur l'écran tactile. Un billet doit sortir avec le numéro T04 affiché
   et la place **E2.3**. Ne pas utiliser `123456` dans cet essai intégré.
3. Comparer le numéro sur le papier et celui de l'écran. Vérifier les lignes
   `T05_REPONSE` : résultat `1`, puis `2`, erreur `0`. Le résultat `2` seul ne
   prouve pas la lisibilité du papier.
4. Après vérification du papier, appuyer sur **J'ai reçu mon billet**. Le banc
   retourne à l'accueil ; cette action n'ouvre aucune barrière et ne lance pas T11.
5. **Récupérer → saisir le numéro du papier → confirmer → présenter Jason.**
   Le lecteur de codes-barres peut être essayé séparément s'il est raccordé ;
   ce jalon n'en revendique pas la validation matérielle.
6. Attendre `ATTENTE_RETRAIT_MANUEL`, avec `clôtures=0`. Taper `sortie` dans le
   terminal pour injecter le départ de la rampe simulée. Attendre `TERMINE`,
   `clôtures=1`. La place du modèle reste occupée, limite déjà identifiée.
7. Taper `fin` ou Ctrl+C. Les rapports `compte_rendu.jsonl` et `impression.jsonl`
   sont conservés dans le nouveau dossier `esa-essais` annoncé au lancement.

Essais complémentaires avant paiement, sur un nouveau lancement si nécessaire :

- Répéter `imprimer` : retour à la même page, **aucun nouveau billet**.
- Cliquer **Réimprimer** : un billet supplémentaire demandé explicitement,
  même numéro, même place, même date T04 ; aucune nouvelle transaction.
- Taper `couper`, puis `reconnecter` : aucun nouveau billet à la reconnexion.
- Sans résultat T05, attendre le délai : numéro toujours affiché, choix
  **J'ai noté le numéro**. Ne pas en déduire que l'impression fonctionne.

## Radar et veille

Le même banc accepte désormais `--radar-reel`. Voir le
[protocole radar/veille](ESSAI_RADAR_VEILLE_T01_T12.md) pour le transfert Git,
les prérequis I2C, les traces et les limites de validation. Sans cette option,
le radar reste simulé comme dans le présent essai.

## Essais logiciels exécutés

Le **2 décembre 2026**, Python 3.12.16 / PyQt6 6.12.1 / python-can 4.6.1 /
paho-mqtt 2.2.0 / Mosquitto 2.0.22 : **26 tests réussis, aucun ignoré**.
Dix tests T05 existants et seize tests du nouvel assemblage, dont les huit
scénarios T12/MQTT hérités. Imprimante, RFID et CAN simulés dans ces tests.

Les scénarios couvrent les données T04, le tarif incompatible, la date conservée,
la séparation des deux canaux CAN, l'absence de repli sur une réponse virtuelle,
la réimpression explicite, la reconnexion sans nouveau billet, et le parcours
jusqu'à la clôture unique. La perte d'une fin de mouvement attend le délai normal
de 30 s ; la suite peut prendre plus d'une minute.

**PC, Mosquitto disponible dans le PATH :**

```bash
cd ~/Projects/Projet-session-5-essai-imprimante &&
QT_QPA_PLATFORM=offscreen PYTHONPATH=prog/tests:prog/rpi:prog \
~/.venvs/esa-t13/bin/python -B -m unittest test_t05_billets test_t12_imprimante -v
```

Le broker automatique écoute uniquement sur `127.0.0.1`, sur un port libre.
`ESA_TEST_MOSQUITTO` permet d'indiquer le chemin de l'exécutable. Les tests ne
contactent pas le broker du laboratoire et n'ouvrent pas `can0`.

## Sources du dépôt

- [Gestionnaire T05](modules/billets.py) et [essai individuel](essais/essai_gestion_billets.py).
- [Page billet T05](interface/qt/pages_billet.py), réutilisée sans modification.
- [T04](modules/facturation.py) : `donnees_billet`, `etat_transaction`, clôture.
- [Firmware impression](../stm32_borne/Core/Src/impression.c) : tarif, UART3,
  résultats CAN et détection des répétitions limitée à son historique.
- [Configuration Borne](../stm32_borne/Core/Src/main.c) : CAN normal, UART3 9600 bauds.
- [Services partagés T01](interface/src/hardware/services.py) et
  [contrôleur](interface/src/controllers/controleur_interface.py).
- [Banc MQTT précédent](ESSAI_PAIEMENT_MQTT.md) et ses limites T03/modèle de places.
