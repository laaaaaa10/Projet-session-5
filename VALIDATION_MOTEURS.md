# Validation de l'intégration moteurs — 3 décembre 2026

Adaptation et intégration : Sedrick Noiseux.
Base : version sans moteurs `9ecd76b` réunie avec le firmware CAN de Javier `dce7fdf`.

## Résultat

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

## Validation matérielle restante

Les mesures d'élévation et essais périphériques transmis par Sedrick sont les
preuves matérielles disponibles. Le cycle intégré avec rotation, prise et
restitution reste à faire sur la maquette. Les tests ci-dessus ne valident ni
l'alignement réel, ni la tenue mécanique, ni les positions estimées du bras.
Voir [le guide et ses sources](VERSION_MOTEURS.md).
