# Intégration ESA hors moteurs T08/T09/T10

Ce profil réutilise l'écran T01 et les modules livrés. Il couvre **déposer → billet
→ barrière → rangement simulé → scanner → paiement → restitution simulée → départ
IR → clôture → place libre**. Chaque lancement crée des données de test isolées.
Ce n'est pas le mode de production.

Le radar est **conservé et activé par défaut**, à la demande de l'opérateur.
Ses erreurs I2C et celles du servo restent visibles. Une erreur de commande servo
interrompt le parcours sans reprise automatique. Une lecture radar manquante
n'est pas présentée comme une absence mesurée ; le réveil tactile reste possible.

## État de validation

| Élément | Raccordé dans ce profil | Tests automatiques | Matériel |
|---|---|---|---|
| Écran, RFID, T04, imprimante/scanner, MQTT | Oui, modules existants | Qt et Mosquitto réels, périphériques remplacés | Essais précédents rapportés réussis ; nouveau parcours à refaire |
| Radar et veille | Oui, radar réel par défaut | Faux I2C ; erreur observable | Veille rapportée fonctionnelle ; I2C instable |
| Barrière T03 | Oui, attente de fermeture estimée avant T11 | Faux PWM, erreur I2C, arrêts, absence de rejeu | `o` / `f` rapportés fonctionnels sans radar ; essai simultané à refaire |
| IR des places | Oui, réels par défaut | Sources séparées, simulation exclue en mode réel | Correspondances IR/DEL 14/14 déjà rapportées validées |
| IR rampe commune | Contrat 0x310/311 raccordé ; option réelle stricte | Présence/départ, refus des injections, réponse manquante | Détecteur auparavant non raccordé ; livraison à confirmer par son responsable |
| DEL des places | Oui, état logique → couleur, suivi ACK | Réservation, occupation, libération, corrélation, délai | À vérifier visuellement dans ce parcours |
| Photorésistance, écran, éclairage des niveaux | Oui, vrais modules T01 | Mesures, réponses T07, ADC invalide exclu | Sens ADC et résultat visuel à vérifier |
| Libération après sortie | Oui, reçu durable T04 + fin T12 | Une seule libération ; ancienne sortie sans effet sur une place réutilisée | À refaire avec les périphériques ; mouvements simulés |
| Démarrage de session | Lanceur et installateur fournis | Installation isolée, fichiers/configuration préservés | À installer et essayer sur le Pi |
| Moteurs et sécurité T08/T09/T10 | **Simulés uniquement** | Vraies machines T11/T12 sur CAN virtuel | **Aucune validation physique par ce profil** |

`prog/rpi/main.py --integration-sans-moteurs` et `./esa-pi` ouvrent ce profil.
Le lancement principal **sans cet argument** reste inchangé : ne pas l'utiliser
pour ces essais sans moteurs. Aucun fichier partenaire T01/T02/T03/T04/T05/T06/
T07/T11 ni firmware STM32 n'est modifié par cet incrément. Le seul fichier partagé
existant modifié est le choix du profil dans `main.py` (quatre lignes).

## Transport et responsabilités

- Un seul `ServiceCAN` ouvre `can0`, pour les périphériques. L'autre canal est
  **virtuel**, réservé au simulateur mécanique.
- Émissions physiques autorisées : `0x080 [01]` (capteurs), `0x302` (IR), `0x340`
  (témoins), `0x130` (éclairage niveaux 1/2), `0x360/361` (impression). Toute autre
  émission est refusée, dont moteurs, arrêt/réarmement et heartbeat RPi.
- Les consignes DEL et éclairage T07 sont regroupées par cible (16 maximum),
  puis envoyées **une à la fois, au plus toutes les 100 ms**, sans attente bloquante
  ni rattrapage en rafale. Une nouvelle couleur remplace celle encore en attente.
  Les lectures IR et les deux trames du billet restent immédiates ; le délai ACK
  T07 commence seulement à l'émission réelle.
- Une erreur d'envoi CAN annule les consignes différées, verrouille le port et
  interrompt l'entrée. Aucun rejeu automatique au retour du transport. Un échec
  d'émission T07 est noté `EMISSION_ECHOUEE`, pas `SANS_REPONSE`.
- Les réponses mécaniques physiques ne valident pas le simulateur. Un IR sélectionné
  réel n'accepte jamais un événement virtuel comme secours. Les arrêts physiques
  `0x001/002/003` sont reçus. L'arrêt T13 coupe la commande du servo et verrouille le
  parcours ; il n'atteste pas une immobilisation mesurée.
- T04 reste le seul consommateur des résultats de paiement T02. `LiberationPlace`
  consulte le reçu T04 après la fin T12, exige les preuves IR, puis libère le modèle
  partagé. Son journal empêche une ancienne sortie de libérer une place réutilisée.
  Une panne entre l'écriture du journal et la mutation mémoire exige une réconciliation.
- T13 connaît le passage réservation/billet/barrière. La mise hors service différée
  termine le dépôt déjà confirmé. Un arrêt immédiat interrompt l'entrée ; aucune
  fermeture ou réouverture automatique n'est lancée.
- Aucun mouvement de barrière au lancement ni à la réinitialisation. L'initialisation
  fermée est manuelle. Pilote T03 inchangé : ouverte 450 µs, fermée 1450 µs, durée
  estimée 0,6 s. Ces réglages restent propres au montage ; aucun capteur de position
  n'a été ajouté.

## Préparer le Pi

Fermer les anciens bancs et l'application normale. Un seul Pi doit publier sur
`esa/Equipe_1`. Arrêter les démos STM32 qui imposent leurs propres couleurs.
Le radar et la barrière sont à tester ensemble ; modifier les branchements hors
tension. Le dernier essai I2C était à **10 000 Hz** ; ce code ne modifie ni cette
fréquence ni `config.txt`.

Depuis le nouveau worktree, **Raspberry Pi** :

```bash
~/.venvs/esa-t13/bin/python -m pip install -r prog/requirements-peripheriques.txt
./esa-pi --radar reel --rampe simulee --operateur
```

Le lanceur utilise la session Wayland locale si lancé par SSH sous le même
utilisateur. MQTT par défaut : broker `10.50.86.13`, port 1883, préfixe
`esa/Equipe_1`, sans TLS. Les variables `ESA_MQTT_*` exportées ont priorité.
L'adresse du broker n'est pas celle du Pi.

`--rampe simulee` est explicite : ce détecteur n'était pas encore livré sur le
montage. Le panneau opérateur permet les injections `entree`, `avance`, `sortie` ;
il se rouvre avec F12. Les places, l'imprimante, le RFID, le radar et le servo
restent réels. Ces commandes existent aussi dans le terminal (+ Entrée).

Quand le responsable confirme le détecteur et son firmware :

```bash
./esa-pi --radar reel --rampe reelle --operateur
```

Dans ce mode, `entree`, `avance`, `sortie` et F5 ne fabriquent aucune détection.
Sans `0x311`, la rampe reste inconnue et empêche la remise en service. Une lecture
IR demandée restée sans réponse avant paiement empêche le gel/débit et arrête le
parcours. Un heartbeat Haut ou une trame de place `0x300` ne remplace pas `0x311`.

## Parcours reproductible

1. **Pi** : panneau opérateur, « Fermer la barrière ». Vérifier visuellement et
   attendre environ une seconde. C'est un mouvement réel.
2. **PC** : console `./esa`, « Remettre en service ». Le diagnostic annonce que
   les moteurs et leur sécurité restent simulés.
3. Présenter la voiture devant la barrière. En mode rampe simulée, utiliser
   « SIMULER présence à l'entrée » ; en mode réel, attendre le détecteur.
4. Écran : **Déposer → badge → place vide → Confirmer le dépôt**. DEL bleue.
   Une voiture sans transaction dans une place ne crée pas une occupation logique
   et ne permet pas de réserver cette place : incohérence signalée en jaune.
5. Vérifier le billet et son numéro, puis **J'ai reçu mon billet**. La barrière
   s'ouvre une seule fois. Utiliser le parcours de numéro noté prévu par T05 si
   l'impression est indisponible ; ne pas déclarer un billet reçu sans l'avoir vérifié.
6. Après ouverture, avancer la voiture. En mode rampe simulée, utiliser « SIMULER
   franchissement ». La barrière se ferme ; sa fin **estimée** précède le début T11.
7. Au message de dépôt, poser la voiture **manuellement** dans la place choisie,
   dans les 30 s. Les moteurs ne la transportent pas. Le vrai IR confirme ; DEL rouge,
   début de facturation T04 une seule fois.
8. **Récupérer → scanner le billet → confirmer → carte avec solde suffisant**.
   Tarif T04 : 10 centimes/minute commencée. Aucun ancien billet ni stationnement
   fictif de 20 minutes n'est injecté dans ce nouveau profil.
9. À **ATTENTE_ABSENCE_PLACE**, retirer manuellement la voiture de sa place dans
   les 30 s. La DEL reste rouge jusqu'à la clôture malgré l'absence physique.
10. Rampe réelle : à **ATTENTE_PRESENCE_SORTIE**, placer la voiture devant le capteur,
    attendre la demande de retrait manuel, puis retirer la voiture. Rampe simulée :
    à **ATTENTE_RETRAIT_MANUEL**, utiliser « SIMULER départ du véhicule restitué ».
11. Vérifier **TERMINE**, une seule clôture, place libre et DEL verte. Représenter le
    badge : aucun nouveau débit. Une ancienne confirmation ne rouvre pas la barrière.

Le délai IR de 30 s est un réglage de banc pour les déplacements manuels. La fenêtre
de paiement reste **60 s**, gérée par T04. Cela ne valide pas les mouvements réels.

## Vérifications complémentaires

- **Radar + barrière** : suivre `radar_disponible`, `radar_erreur`, `BARRIERE_ERREUR`.
  Les erreurs 121 précédentes n'ont pas été corrigées matériellement. Une erreur
  servo arrête la séquence sans relance ; le tactile réveille encore l'écran.
- **Veille** : hors transaction, s'éloigner 30 s ; revenir ou toucher. Pendant le
  paiement ou l'attente de retrait, l'écran reste actif.
- **Luminosité** : masquer/éclairer la photorésistance du STM32 Borne ; vérifier
  l'ADC, l'écran et les deux niveaux. `T07_REPONSE` ne remplace pas le contrôle visuel.
- **Arrêt différé** après création du billet ou après paiement : terminer le parcours
  confirmé ; attendre HORS_SERVICE, sans nouvelle admission.
- **Arrêt immédiat** pendant ouverture/retrait : aucune suite ni clôture anticipée.
  Un dépôt confirmé interrompu reste à réconcilier. Réinitialiser ne résout pas sa
  transaction et ne reprend pas ses mouvements.
- **MQTT** : `couper`, puis `reconnecter`, agissent sur le client Pi seulement.
  Le résultat final reste corrélé, sans répétition du paiement ou du mouvement.

Journaux : `~/esa-essais/paiement-.../`. Ils peuvent contenir des identifiants de
comptes/billets : ne pas les publier dans une PR publique. Les données de test
ne remplacent jamais les données actives de l'application.

## Diagnostic CAN du 2 décembre 2026

Le premier essai du profil a révélé une erreur d'émission **105 / No buffer space
available**, avant dépôt et paiement. La rafale initiale de 14 consignes DEL
pouvait dépasser la file `can0` de 10 trames. Le raccordement temporise maintenant
ces consignes et inclut un essai avec une file de capacité limitée. Cela ne prouve
pas que toute erreur 105 vient de cette seule rafale : un transport bloqué peut
également remplir sa file.

Sur matériel, après fermeture du banc et redémarrage de `can0`, la demande
`0x080 [01]` a reçu une mesure Borne `0x320`. La demande T06 `0x302 [01]` n'a reçu
aucune `0x301` dans les deux secondes. L'écoute passive n'a pas observé les
heartbeats Haut `0x041` et Bas `0x042`, même pendant six secondes de lecture
brute sans les filtres de ServiceCAN. Les voyants Bas/Haut ont été rapportés
actifs et clignotants. La liaison Pi/Borne fonctionne pour cette lecture ; les
fonctions Bas/Haut restent à retrouver. Les compteurs RX abandonnés sont des
compteurs cumulés, pas une preuve de l'origine du défaut.

Le code `stm32_borne` livré pour l'imprimante ne publie pas de heartbeat périodique.
Les codes William dans `stm32_bas` et `stm32_haut` prévoient leurs heartbeats ;
le binaire réellement chargé sur chaque carte doit être vérifié par son responsable.
Ne pas utiliser le bouton bleu comme simple test de communication : le programme
Haut peut l'associer à des essais mécaniques.

Après correction et contrôle du montage, un **nouveau lancement du banc** crée
ses données de test et revient HORS_SERVICE. Ne pas effacer les journaux d'un
parcours confirmé interrompu pour prétendre l'avoir terminé. La cadence corrigée
reste à essayer sur le Pi ; le radar reste activé, ses erreurs I2C ne sont pas
corrigées par ce changement CAN.

## Démarrage de session

Après validation et depuis le worktree qui restera installé, **Pi** :

```bash
./esa-pi --installer-demarrage
```

Crée `~/.config/autostart/esa-pi-integration.desktop` et, si absente, la configuration
`~/.config/esa/pi-mqtt.json`. Conserve une configuration existante. À la prochaine
session graphique, écran et panneau opérateur s'ouvrent **hors service**, radar réel,
rampe simulée, moteurs simulés, données de test neuves. Aucun mouvement au lancement.

Cela ne configure pas l'auto-login du Pi. Un verrou utilisateur évite deux instances
lancées par `./esa-pi` ; fermer les anciens scripts démarrés directement reste requis.
Journaux de lancement : `~/esa-essais/demarrage-...log`.

Désactiver en conservant la configuration :

```bash
./esa-pi --retirer-demarrage
```

## Tests sur PC sans matériel

Mosquitto doit être installé ou indiqué par `ESA_TEST_MOSQUITTO`.

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=prog/tests:prog/rpi:prog \
~/.venvs/esa-t13/bin/python -B -m unittest \
  test_t12_cadence_can test_t12_peripheriques test_t12_lancement_pi -v
```

Les tests injectent faux I2C et servo ; ils n'ouvrent ni I2C réel ni can0.

Validation du 2 décembre 2026 : **381 tests de non-régression réussis**, sans test
ignoré, couvrant T01/T03/T04/T05/T11/T12/T13 et les bancs MQTT/imprimante/radar.
**19 tests ciblés du nouveau profil et du lanceur réussis après la revue finale**,
y compris la fermeture propre sur SIGTERM. Ce second passage reprend des tests
déjà inclus dans le groupe précédent ; les nombres ne sont pas à additionner.
Correctif CAN 105 : **28 tests ciblés réussis** après correction (file limitée,
cadence et regroupement T07, erreurs sans rejeu, parcours Qt/MQTT, lancement).
Les 36 autres tests imprimante/radar du passage de régression ont également réussi.
Les essais attendent les émissions différées réelles du faux transport et le
heartbeat final du moteur simulé, sans élargir les conditions de sécurité.
Ces chiffres décrivent des essais automatiques sur PC, pas une validation matérielle.

## Sources et limites restantes

- [Choix du profil](main.py), [assemblage](outils/essai_peripheriques.py).
- [T03 entrée](modules/entree.py), [barrière](modules/barriere.py),
  [réservation](modules/reservation.py), [T11](modules/depot.py).
- [Contrat de sortie](api/mecanique_retrait.py), [T04](modules/facturation.py),
  [T12](modules/retrait.py), [modèle partagé](modules/stationnement.py).
- [Luminosité](modules/luminosite.py), [éclairage](modules/eclairage.py),
  [contrat T07](../stm32_haut/Core/Inc/t07_del.h).
- Document maître ESA v0.5 : T01, T03, T04, T12, T13 ; protocole CAN v1.6 §6 et §8.
- [SocketCAN — noyau Linux](https://www.kernel.org/doc/html/latest/networking/can.html),
  [interface python-can](https://python-can.readthedocs.io/en/stable/interfaces/socketcan.html).
- [Autostart freedesktop](https://specifications.freedesktop.org/autostart/latest/),
  [format Exec](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html).

Restent dépendants des responsables matériel : fiabilisation I2C radar/PCA9685,
livraison et validation IR de rampe, confirmations et interverrouillages mécaniques
réels. La bascule vers la production et les données persistantes actives n'est pas
faite par ce profil. Les adaptations restent isolées pour respecter le code des
partenaires pendant les essais.
