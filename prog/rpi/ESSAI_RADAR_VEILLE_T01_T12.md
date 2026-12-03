# Radar C4001 et veille T01 dans le banc de retrait

Le raccord réutilise `RadarPresence`, `GestionVeille` et la fenêtre T01 existants.
Il ajoute `--radar-reel` au banc imprimante/paiement et un journal d'observation.
Les fichiers de T01, T02, T03, T04, T05 et des STM32 ne sont pas modifiés.

## État et limites

| Élément | Développé | Simulation | Matériel | Application principale |
| --- | --- | --- | --- | --- |
| Radar C4001 et veille | Déjà présents dans T01 | Tests T01 existants et nouvel assemblage | Lectures présence/absence obtenues, mais liaison I2C instable au premier essai | Déjà reliés dans `Services` et `ControleurInterface` |
| Option radar réel du banc | Ajoutée ici | Veille, réveil, panne, transaction et isolation CAN testés | Parcours intégré à essayer | Banc distinct, lancement normal inchangé |
| Imprimante, scanner, écran, RFID et MQTT | Réutilisés | Scénarios du banc conservés | Parcours annoncé fonctionnel par l'opérateur | Cet essai ne valide pas le dépôt physique |
| Moteurs, rampe IR, barrière et sécurité mécanique | Simulateurs explicites | Exercés par les tests de retrait | Non validés par ce banc | Aucun nouveau raccord matériel |

La veille est une **page noire plein écran**, pas un arrêt du système ni une
extinction du rétroéclairage. Le délai T01 reste 30 s sans présence ni toucher.
Le délai commence après la déclaration d'absence du radar : son maintien interne
s'ajoute éventuellement au temps mesuré depuis le départ physique d'une personne.
Une opération active conserve l'affichage. Un réveil ne remet pas T13 en service.

Le radar indique la présence d'une personne devant la borne. Il ne remplace ni
les IR des véhicules T06 ni un interverrouillage mécanique. En cas de panne I2C,
le journal note `presence=null`, jamais une absence mesurée. La politique T01
existante autorise alors la veille hors transaction et le réveil tactile.
Les délais de détection d'indisponibilité de T01 sont conservés.

Le banc ne configure pas le radar et ne change pas la fréquence du bus I2C.
Il ne lit que le registre `0x10`, sur I2C 1, adresse `0x2A` par défaut.
Le raccourci de simulation F2 est neutralisé pour ce radar réel.
Les compteurs d'erreur ne sont ni effacés à la reconnexion ni masqués par un faux
capteur. Une reprise de lecture ne redémarre aucune séquence mécanique.

Le premier comparatif matériel à 100 kHz a échoué avec la lecture octet comme
avec la lecture bloc. **Changer seulement l'appel SMBus n'a pas corrigé la liaison.**
Un second comparatif à 10 kHz, fréquence effective vérifiée sur le Pi, conserve
une forte majorité d’erreurs. La baisse de fréquence n’a pas rétabli la liaison.
L’opérateur poursuit les essais fonctionnels avec le réveil tactile de secours ;
le radar reste noté instable sur matériel. Le Pi reste actuellement réglé à
10 kHz par son `config.txt`, sans prétendre que ce réglage corrige le problème.
La vérification du câblage et du capteur reste à reprendre avec son responsable.
`--lecture-radar bloc` reste une option de comparaison avec l'accès du fabricant ;
le mode par défaut `octet` conserve l'appel du pilote T01 actuel.

## Transfert Git

La branche reprend `main` à `4d372d9`, ainsi que les branches des bancs MQTT et
imprimante. Leur ordre de fusion reste : MQTT, imprimante, puis radar/veille.
Ne pas effacer les anciens worktrees ou changements locaux.

**PC**, après téléchargement de `ESA_T12_RADAR_VEILLE.bundle` dans `~/Downloads` :

```bash
cd ~/Projects/Projet-session-5 &&
git fetch origin &&
git fetch ~/Downloads/ESA_T12_RADAR_VEILLE.bundle integration-t12-t01-radar &&
git worktree add -b integration-t12-t01-radar ../Projet-session-5-essai-radar FETCH_HEAD &&
git -C ../Projet-session-5-essai-radar push -u origin integration-t12-t01-radar
```

**Raspberry Pi**, répertoire d'essai neuf :

```bash
cd ~/Projects/Projet-session-5 &&
git fetch origin &&
git worktree add --detach ../Projet-session-5-essai-radar origin/integration-t12-t01-radar
```

## Essai sur le Pi

Fermer l'ancien banc et l'essai individuel radar avec Ctrl+C. Le radar doit être
raccordé en I2C ; le module Python `smbus2` doit être installé dans le venv ESA.
Le mode réel n'utilise jamais un simulateur si cette dépendance ou le bus manque.
L'imprimante, le lecteur USB et le RFID restent ceux des essais précédents.

**Raspberry Pi**, écran Wayland local depuis SSH :

```bash
cd ~/Projects/Projet-session-5-essai-radar &&
XDG_RUNTIME_DIR=/run/user/1000 \
WAYLAND_DISPLAY=wayland-0 \
QT_QPA_PLATFORM=wayland \
ESA_MQTT_HOTE=10.50.86.13 \
ESA_MQTT_PORT=1883 \
ESA_MQTT_PREFIXE=esa/Equipe_1 \
ESA_MQTT_TLS=0 \
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_paiement_imprimante.py \
  --imprimante-reelle --rfid-reel --radar-reel
```

1. Vérifier `RADAR RÉEL` au démarrage, puis les lignes `T01` :
   `disponible=true`, `erreur=""`. Une disponibilité instable ne valide pas le radar.
2. Se placer devant le radar : `presence=true`. L'écran reste actif.
3. S'éloigner et ne plus toucher l'écran. Après `presence=false`, attendre 30 s :
   `en_veille=true`, `page="veille"`, écran noir. Si la présence reste vraie,
   vérifier la zone détectée avant de modifier le délai de veille.
4. Revenir devant le radar : retour à l'accueil. Le service reste HORS_SERVICE
   si le PC n'a pas demandé sa remise en service. Un toucher peut aussi réveiller
   l'écran ; le premier appui ne doit pas déclencher une opération.
5. PC : **Remettre en service**. Terminal Pi : `imprimer`. Confirmer le billet
   reçu sur l'écran, choisir **Récupérer**, scanner le nouveau billet, confirmer
   le montant et présenter la carte de paiement. Les mouvements restent virtuels.
6. À `ATTENTE_RETRAIT_MANUEL`, laisser le radar déclarer l'absence et attendre
   plus de 30 s : l'écran doit rester sur le retrait, `transaction_active=true`,
   `clôtures=0`.
7. Taper `sortie` dans le terminal pour simuler le départ : `TERMINE`, une seule
   clôture. La place logique encore occupée reste une limite du raccord précédent.
8. Taper `fin`. Le dossier annoncé conserve `radar_veille.jsonl`,
   `impression.jsonl` et `compte_rendu.jsonl`. Garder ces traces localement ;
   elles ne constituent pas une validation des mouvements ou des IR réels.

Ne pas lancer l'application normale avec `SIMULATION=False` pour cet essai.
Le banc garde son bus mécanique virtuel et son port CAN imprimante limité aux
trames `0x360/0x361`, avec réception `0x230`. La luminosité ambiante reste simulée.

## Essais logiciels reproductibles

Le 2 décembre 2026 : **42 tests réussis, aucun ignoré**. Huit essais ciblés
(radar observé et veille dans le banc), douze scénarios imprimante/MQTT réexécutés
avec le radar raccordé à un faux I2C, vingt et un tests T01 existants et un
parcours imprimante sans l’option radar pour vérifier le fonctionnement antérieur.


**PC**, Mosquitto installé, aucune connexion au broker du laboratoire :

```bash
cd ~/Projects/Projet-session-5-essai-radar &&
QT_QPA_PLATFORM=offscreen PYTHONPATH=prog/tests:prog/rpi:prog \
~/.venvs/esa-t13/bin/python -B -m unittest \
  test_t01_radar test_t01_veille test_t12_radar_veille \
  test_t12_imprimante.TestsParcoursImprimante.test_page_billet_t04_puis_retrait_sans_commande_mecanique_sur_port_imprimante -v
```

`ESA_TEST_MOSQUITTO` peut préciser le chemin de Mosquitto. Le broker des tests
écoute sur `127.0.0.1` et un port libre. I2C, CAN, RFID et imprimante sont simulés
ici ; le pilote radar, la fenêtre, T04 et les machines de service/retrait sont réels.
L'horloge de veille est accélérée dans les tests ; le banc matériel garde 30 s.

## Sources

- Document maître ESA T01–T13 v0.5, p. 2 : radar I2C, écran noir, maintien pendant
  une transaction. L'interface individuelle T01 v1.1 est citée dans le code ;
  aucune copie indépendante n'a été retrouvée pendant cette étape.
- [Radar T01](modules/radar_presence.py), [veille](interface/src/controllers/gestion_veille.py),
  [contrôleur](interface/src/controllers/controleur_interface.py) et
  [page noire](interface/src/views/ecran_veille.py).
- [Pilote Raspberry Pi DFRobot](https://github.com/DFRobot/DFRobot_C4001/blob/master/python/raspberrypi/DFRobot_C4001.py) :
  `DFRobot_C4001_I2C.read_reg`, lecture en bloc. L'erreur I2C reste une erreur.
- [Documentation Raspberry Pi](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README) :
  `i2c_arm_baudrate`, valeur par défaut 100000 Hz. Une modification sur le Pi est
  un réglage de la machine, pas un changement automatiquement appliqué par le banc.
