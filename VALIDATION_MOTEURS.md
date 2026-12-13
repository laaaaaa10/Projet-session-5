# Validation de l'intégration moteurs — 3 décembre 2026

Adaptation et intégration : Sedrick Noiseux.
Base : version sans moteurs `9ecd76b` réunie avec le firmware CAN de Javier `dce7fdf`.

## Diagnostic des arrêts et conservation du premier motif

**66 tests et 13 sous-tests réussis**, aucun test ignoré, sur cinq fichiers :

| Tests (préfixe `prog/tests/`) | Résultat |
| --- | --- |
| `test_moteurs_reels.py`, `test_t12_cadence_can.py` | 27 tests, 4 sous-tests |
| `test_borne_moteurs.py` | 5 tests |
| `test_t12_peripheriques.py` | 17 tests, 9 sous-tests |
| `test_borne_persistante.py` | 17 tests |

Les tests Qt tournent dans des processus séparés avec Mosquitto local et des
doubles CAN. Un arrêt externe injecté pendant le soulèvement reste visible dans
le panneau opérateur après la cascade d'arrêts T13 ; le fichier garde la trame,
le premier motif et le mouvement interrompu. Les tests vérifient aussi que le
retour des heartbeats ne réarme pas, qu'un journal défaillant n'empêche pas
l'arrêt, et qu'un nouveau référencement explicite ouvre un nouveau diagnostic.
Le parcours dépôt/paiement/retrait et la persistance ont également été vérifiés.

Le journal réel `paiement-20261203-173252-dlckypy3` montre l'arrêt 4,704 s après
la commande de soulèvement, mais ne contient pas les réceptions CAN nécessaires
pour identifier son premier déclencheur. **Cause réelle encore indéterminée** ;
ce correctif ne constitue pas une validation matérielle ni une correction prouvée
du déclencheur. Guide : [DIAGNOSTIC_ARRET_MOTEURS.md](DIAGNOSTIC_ARRET_MOTEURS.md).

## Clôture après récupération manuelle d'un véhicule

**60 tests réussis**, sans test ignoré, sur les outils de résolution et T04.
Le nouveau mode explicite `--retrait-manuel` traite un retrait payé interrompu
après confirmation de récupération physique par l'opérateur, même si les anciens
indicateurs IR sont faux après un redémarrage. Il les conserve dans l'historique.

Validation : `test_resolution_sortie_operateur.py`,
`test_resolution_retrait_manuel.py`, `test_t04_facturation.py`.
Les 59 tests initiaux ont réussi, puis le test de l'invocation CLI complète a
réussi séparément. Les tests utilisent les vrais propriétaires T02/T04 et des
fichiers synthétiques : clôture unique, comptes/débits/service inchangés, sauvegarde,
refus des paiements incertains ou mal corrélés, refus si application ouverte,
reprise explicite après coupure, conservation des mesures et libération logique.

L'essai réel 355883, place 2, reste à clôturer sur le Pi avec les preuves réelles.
La voiture retirée et la fourche vide ont été confirmées par Sedrick.
Aucune commande moteur n'est émise par cet outil ; le référencement reste distinct.
Voir [RETRAIT_MANUEL_APRES_INTERRUPTION.md](RETRAIT_MANUEL_APRES_INTERRUPTION.md).

## Correctif IR pendant la prise

**263 tests et 19 sous-tests réussis**, aucun test ignoré, sur 15 fichiers concernés.
Cette validation ciblée ne remplace pas le décompte historique des autres versions.
Les fichiers Qt sont exécutés dans des processus distincts, avec Mosquitto local
et les doubles CAN explicites, sans liaison à la maquette.

| Tests (préfixe `prog/tests/`) | Résultat |
| --- | --- |
| `test_t12_prise_ir.py test_t12_retrait.py test_t12_lecture_ir.py` | 89 tests, 6 sous-tests |
| `test_t12_raccordement.py` | 24 tests |
| `test_moteurs_reels.py` | 13 tests, 4 sous-tests |
| `test_borne_moteurs.py` | 4 tests |
| `test_borne_persistante.py` | 17 tests |
| `test_t12_service_integration.py test_t12_service_qt.py` | 46 tests |
| `test_t12_integration_paiement_reel.py test_t12_paiement_mqtt.py` | 22 tests |
| `test_t12_peripheriques.py` | 17 tests, 9 sous-tests |
| `test_interface_graphique.py test_t12_cadence_can.py test_resolution_sortie_operateur.py` | 31 tests |

Avant correction, le même message que sur la photo a été reproduit avec un
soulèvement accepté mais non terminé : absent → place déclarée libérée → présent
→ défaut. Après correction, les oscillations pendant la prise n'autorisent aucun
transport ; la rétraction terminée et l'absence récente sont toutes deux requises.

Les régressions vérifient également une voiture encore présente après rétraction,
une absence périmée, une fin sans ACK, la présence reçue dans le même lot que la fin,
une réapparition après prise validée et un changement connu seulement par snapshot.
L'arrêt conserve son affichage de paiement accepté, sans roue d'attente ni annonce
d'arrivée ; un paiement incertain n'affiche pas ce badge.

La mise à jour ne débloque ni ne clôture automatiquement l'essai réel déjà payé.
**Validation matérielle à faire après résolution de cet essai** ; son journal CAN
reste nécessaire pour corréler l'arrêt au mouvement exact. Guide et sources :
[CORRECTIF_PRISE_IR.md](CORRECTIF_PRISE_IR.md).

## Intégration du nouveau code Javier `4f8b448`

**710 tests et 178 sous-tests réussis**, aucun test ignoré. Les 48 fichiers de test
ont été exécutés séparément : 44 avec tests, quatre squelettes sans tests
(`test_t01.py`, `test_t08.py`, `test_t09.py`, `test_t10.py`).
Le nouveau contrat C apporte des assertions T08/T09/T10 effectives dans
`test_moteurs_haut_compile.py` ; les anciens squelettes ne sont pas comptés comme validation.

La fusion conserve le correctif de confirmation opérateur, les preuves de paiement,
les délais réels et les contrôles stricts de la branche. La séquence de dépôt vérifie
les positions, déploie la fourche, attend la voiture avec la barrière ouverte, puis
soulève seulement après confirmation et fermeture estimée de la barrière.

Contrôles spécifiques :

- Déploiement terminé avant ouverture ; ACK seul et fin absente n'ouvrent pas.
- Aucun soulèvement ni début de facturation pendant l'attente de la voiture.
- Un défaut de sécurité interdit immédiatement l'ouverture, sans attendre T13.
- Dépôt → persistance/redémarrage → paiement → retrait avec confirmations opérateur.
- Vrais `parking_high.c` et `parking_high_can.c` compilés par GCC hôte avec leurs
  en-têtes, `-Wall -Wextra -Werror`, puis exécutés avec doubles de HAL/pilotes/capteurs.
- Home, `050` sans mouvement si déjà référencé, dépôts 1/10/14 et retrait 10,
  ordre acceptation/fin, boîtes CAN temporairement pleines, perte Pi au repos et
  en mouvement, arrêt pendant rotation puis refus de Home si l'angle est perdu.

Les doubles C représentent un monde idéal et ne valident pas les broches, les
temporisations électriques, la force ou les positions physiques. Aucune image ARM
n'a été compilée ici et aucun nouveau test matériel n'a été effectué. Le Home
automatique de `main.c` est documenté ; l'app garde sa procédure de référencement local.

Les résultats détaillés de chaque processus sont livrés dans `validation/` du
paquet d'intégration. Guide : [INTEGRATION_JAVIER_MOTEURS.md](INTEGRATION_JAVIER_MOTEURS.md).

## Correctif du délai de sortie opérateur

**193 tests et 10 sous-tests réussis**, aucun test ignoré, sur les fichiers concernés
par ce correctif. Les fichiers Qt ont chacun été lancés dans leur propre processus.
Ce contrôle ciblé ne constitue pas une nouvelle exécution des 691 tests initiaux.

| Commande pytest (préfixe `prog/tests/`) | Résultat |
| --- | --- |
| `test_t12_retrait.py` | 57 tests |
| `test_resolution_sortie_operateur.py test_t04_facturation.py test_t12_raccordement.py test_t12_lecture_ir.py` | 96 tests, 6 sous-tests |
| `test_moteurs_reels.py test_installation_borne.py test_t12_lancement_pi.py` | 21 tests, 4 sous-tests |
| `test_borne_persistante.py` | 17 tests |
| `test_borne_moteurs.py` | 2 tests |

Régressions vérifiées : retour de 43 s puis attente de 180 s avant confirmation,
absence de clôture sans présence puis départ, absence de nouveau mouvement pendant
l'attente. Le délai moteur, les heartbeats et la confirmation IR de place restent
obligatoires. Le profil avec IR de sortie conserve son délai existant.

Le panneau reste visible après un refus ou une confirmation, avec sa consigne dans
l'écran 1024 × 600. Le vrai écran Qt et un broker MQTT local ont parcouru dépôt,
redémarrage, paiement et retrait avec le double firmware explicite.

L'outil de résolution utilise les vrais T02/T04 et des fichiers temporaires :
diagnostic sans écriture, refus si borne ouverte ou preuves insuffisantes, sauvegarde,
clôture unique, fichiers comptes/opérations/service inchangés, reprise explicite après
coupure entre T04 et T12, et annulation des écritures T12 si une écriture échoue.
Il ne réarme aucun moteur et ne produit aucun événement IR.

**Sur la maquette** : Sedrick a confirmé le dépôt à la place 5 et la restitution
physique à la sortie. Le billet 457234 est resté en défaut après expiration de la
confirmation opérateur. Le retrait complet après correction reste à valider ;
l'outil de résolution n'a pas été exécuté sur les données réelles du Pi ici.

## Validation initiale de la version moteurs `1617d97`

**691 tests et 178 sous-tests réussis**, fichiers exécutés dans des processus Python
séparés. Les essais avec broker sont activés (`ESA_TEST_BROKER=1`) : aucun test ignoré.
46 fichiers Python parcourus : 42 contiennent des tests ; `test_t01.py`, `test_t08.py`,
`test_t09.py` et `test_t10.py` sont des squelettes sans assertion collectable.
La présence de ces quatre fichiers ne constitue donc aucune validation matérielle.

Environnement : Linux x86_64, Python 3.12.16, PyQt6 hors écran, python-can et
Mosquitto 2.0.22 local. Les actionneurs et capteurs sont des doubles explicites.
Le Pi et ses STM32 ne sont pas accessibles dans cet environnement.

La commande regroupant tous les fichiers dans un même processus a provoqué un
segmentation fault natif de Qt pendant la création d'un ancien banc périphériques.
Aucun verdict global n'est tiré de cette exécution interrompue. Chaque fichier a
ensuite été exécuté dans un processus neuf et a réussi. Ce résultat ne démontre
pas que la cause du plantage Qt regroupé est corrigée.

## Contrôles du nouveau profil

- Aucun déplacement, référencement ni simulateur STM32 au démarrage.
- Refus d'une commande moteur avant référencement local explicite.
- Accords Haut/Borne seuls insuffisants : états moteurs postérieurs exigés.
- Réinitialisation T13 après intervention : aucune émission de mouvement.
- Surveillance des trois heartbeats, de leur progression, des états moteurs et
  du travailleur application. Perte puis retour ne réarme pas.
- Détection d'un autre émetteur `040`, notamment l'ancienne boucle `cansend`.
- Mouvement de 43 secondes accepté avec surveillance continue ; limite de 90 secondes.
- Fin sans acceptation, mauvaise cible, dépassement ou arrêt : verrouillage et arrêt.
- ACK dupliqué sans prolongation du délai ; état IR de place invalide rejeté.
- Rampe opérateur distincte de la source CAN, sans émission physique `310/311`.
- Parcours réel de l'application sur double firmware : dépôt, conservation du solde
  et du stationnement après relancement, nouveau référencement, paiement puis retrait.
- Ordre exact des commandes comparé aux parcours de Javier ; transport de sortie
  au niveau 1 avant la rotation 0. Aucun double paiement ou clôture anticipée.
- Installation réelle/sans moteurs/réinstallation : même stockage et MQTT conservé.
- Panneau intégré inspecté à 1024 × 600 ; arrêt disponible dans la fenêtre principale.
- Syntaxe Python/Bash et `git diff --check` sans erreur.

## Reproduire

Depuis la racine du dépôt avec les dépendances de test et Mosquitto disponibles :

```bash
export QT_QPA_PLATFORM=offscreen
export ESA_TEST_BROKER=1
export PYTHONPATH="$PWD/prog/rpi:$PWD/prog"
for fichier in prog/tests/test_*.py; do
    case "$fichier" in
        */test_t01.py|*/test_t08.py|*/test_t09.py|*/test_t10.py) continue ;;
    esac
    python -m pytest -q "$fichier" || exit 1
done
```

Si nécessaire, définir `ESA_TEST_MOSQUITTO` avec le chemin de l'exécutable du broker.
Cette variable concerne uniquement les essais, pas la configuration MQTT du Pi.
Les journaux de cette validation accompagnent l'archive de livraison.

## Validation matérielle restante après correctif

Les mesures d'élévation, les essais périphériques, le dépôt intégré réussi et la
restitution physique rapportés par Sedrick constituent les observations disponibles.
Le retour et la clôture du retrait avec le nouveau profil restent à vérifier.
Les tests logiciels ne valident ni l'alignement réel, ni la tenue mécanique,
ni les positions estimées du bras.
Voir [le guide et ses sources](VERSION_MOTEURS.md).
