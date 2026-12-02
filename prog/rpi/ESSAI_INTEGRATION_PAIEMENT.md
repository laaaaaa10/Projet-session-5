# Essai T01/T02/T03/T04/T12 sans moteurs réels

Base examinée le 2 décembre 2026 : `bbcb842e89d85aa8a5d82d8b30ab9b17ff8dbf1e`.
Branche : `integration-t12-t04-sans-moteurs`. Aucun fichier existant modifié.

## Résultat de l'examen

T04 est maintenant livré dans `modules/facturation.py`. Sa fabrique construit
une base SQLite et les raccords T03/T11 appellent cet objet. Les paiements,
fenêtres de 60 secondes et clôtures sont persistants. Le vrai T04 reste le seul
consommateur des résultats T02.

Le lancement normal de T01 utilise encore `SIMULATION = True`. Son
`ServicesSimules._creer_transaction()` renvoie 1, 2, etc., sans créer de
transaction T04. Reproduction constatée : numéro 1, état T04 `None`, puis
`ValueError: Transaction inconnue : 1` au début de facturation. Ce même mode
utilise les données actives et tente de construire la vraie barrière : il ne
convient pas pour cet essai sans actionneurs.

Le banc ajouté utilise `Services(simulation=True)` directement, avec des données
neuves et les vrais raccords T04, puis injecte uniquement la préparation
financière T12 dans le point prévu du travailleur Qt. Les fichiers de T01,
T02, T03, T04, les firmwares et l'application de production sont conservés.

`creer_module_t12()` reste indisponible dans le lancement normal : l'assemblage
mécanique, les observations de sécurité et T13 ne sont pas activés par ce banc.
Les autorisations du banc ne constituent pas des confirmations matérielles.

## Ce qui est exécuté

| Élément | Code exécuté | Validation de ce jalon |
| --- | --- | --- |
| T01 | Vraie fenêtre tactile et vrai travailleur Qt | Parcours automatisé sur PC ; saisie et paiement sur tactile du Pi observés le 2 décembre |
| T02 | Vrais comptes CSV et garde RFID | Lecteur réel essayé avec `--rfid-reel` : deux refus, paiement intégral et représentation du badge |
| T03 | Vraie réservation et vrais raccords de transaction | Création persistante T04 et dépôt virtuel testés |
| T04 | Vraie facturation et vraie base SQLite | Paiement, refus, annulation, échéance, recalcul et absence de double débit testés |
| T12 | Vrai `GestionDemandeRetrait` | Préparation financière testée ; aucun `GestionRetrait` mécanique instancié |
| CAN, STM32, T05, T11, IR, barrière, radar | Simulateurs existants, bus virtuel propre à ce processus | Aucun essai matériel de ces éléments |
| T13/MQTT | Non démarré dans ce banc | Aucun essai réseau ou de service T13 ajouté |

Il n'y a pas de reprise vers la mécanique après paiement : l'écran affiche
« Paiement validé. Fin de l'essai sans mouvement. » Aucune sortie ni clôture
n'est inventée. La transaction reste `RETRAIT`, et la place reste occupée.
La fermeture interrompt le journal T12 sans rejouer ni rembourser le paiement.

## Commandes

Depuis la racine du worktree, dans un terminal de la session graphique.

### Dépendances du Python utilisé

Le Pi a d'abord signalé `No module named 'PyQt6'`, puis
`No module named 'serial'`. Une bibliothèque disponible pour le Python système
n'est pas nécessairement visible dans `~/.venvs/esa-t13`.

Installer Qt dans cet environnement :

```bash
~/.venvs/esa-t13/bin/python -m pip install --only-binary=:all: -r prog/rpi/requirements-qt.txt
```

Pour le lecteur réel, ses imports sont `serial`, `gpiozero` et `lgpio`.
Les outils de développement servent seulement si pip doit compiler lgpio :

```bash
sudo apt update &&
sudo apt install -y python3-dev swig liblgpio-dev &&
~/.venvs/esa-t13/bin/python -m pip install pyserial gpiozero lgpio &&
~/.venvs/esa-t13/bin/python -c "import serial, gpiozero, lgpio; print('Dépendances RFID : OK')"
```

Une erreur fatale au démarrage du travailleur affiche « hors service » dans
T01 et grise les boutons. Lire la ligne `ERREUR | demarrage` dans le terminal ;
ne pas contourner cette erreur par une mise en service forcée.

### Lancement

**PC : écran et cartes simulées**

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_integration_paiement.py --fenetre
```

**Raspberry Pi : écran tactile et lecteur RFID réels**

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_integration_paiement.py --rfid-reel
```

**Depuis SSH, vers le bureau du Pi déjà ouvert**

Vérifier avec `loginctl` qu'une session Wayland locale est ouverte sous le
même compte que SSH. Le lancement suivant convient à un affichage `wayland-0` :

```bash
cd ~/Projects/Projet-session-5-essai-paiement &&
XDG_RUNTIME_DIR="/run/user/$(id -u)" \
WAYLAND_DISPLAY=wayland-0 \
QT_QPA_PLATFORM=wayland \
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_integration_paiement.py --rfid-reel
```

Revérifier le nom de l’affichage sur une autre installation. Elles ne créent pas de bureau si aucune session n'est ouverte.

Les options habituelles `--port`, `--gpio`, `--chip` et `--delai-ms` du lecteur
sont acceptées. Valeurs par défaut : `/dev/ttyAMA0`, GPIO 17, chip 0, 500 ms.
En cas de droits GPIO insuffisants, utiliser le même interpréteur avec les
permissions employées pour les essais T02, et un nouveau dossier explicite :

```bash
sudo -E ~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_integration_paiement.py \
  --rfid-reel --dossier "$HOME/esa-essais/paiement-$(date +%Y%m%d-%H%M%S)"
```

Arrêter l'autre application Pi ou le banc qui utilise déjà le lecteur RFID.
Ne pas modifier `config.py` ni lancer `ecran_tactile.py` pour ce test.

Aucun accès à `can0`. La création d'un CAN non virtuel et d'une barrière non
simulée est refusée. Une erreur d'ouverture du lecteur réel n'entraîne jamais
un repli sur des cartes simulées. Les boutons de carte n'existent qu'en mode PC.

## Parcours opérateur

Le terminal annonce un vrai numéro T04 à six chiffres. Le véhicule de cette
transaction a été déposé **par injection de banc**, place 10, environ 19 minutes
plus tôt ; ce n'est pas un dépôt matériel observé. Le montant initial est
calculé par T04 et augmente avec le temps jusqu’au gel.

1. Sur le tactile, choisir **Récupérer** et entrer le numéro affiché dans le terminal.
2. Confirmer ; vérifier le montant affiché et l'ouverture de la fenêtre de 60 s.
3. Présenter Lucia puis la retirer : son solde de test est insuffisant : le paiement
   doit être refusé sans débit partiel.
4. Avant l'échéance, présenter Jason : ce compte doit pouvoir payer
   le montant intégral. L'essai s'arrête à la validation financière.
5. Retirer puis représenter Jason : aucun second débit ne doit apparaître.
6. Fermer avec Échap, Alt+F4 ou Ctrl+C dans le terminal.

Pour l'expiration, relancer dans de nouvelles données, ouvrir la fenêtre et
ne présenter aucune carte pendant 60 secondes. L'écran doit annoncer
l'expiration ; une nouvelle demande pour le même billet recalcule depuis le
même dépôt. Pour l'annulation, utiliser le bouton avant le paiement.

Le dépôt peut aussi être parcouru : carte, sélection de place, confirmation,
billet virtuel puis franchissement IR injecté après 3 s. T11 fonctionne sur
son ascenseur virtuel et appelle le vrai T04 au dépôt. Le test automatisé
vérifie ce raccord. Il ne valide ni la barrière ni les moteurs réels.

## Données et compte rendu

Chaque lancement crée un nouveau dossier `~/esa-essais/paiement-...`. Il utilise
les comptes modèles du dépôt, pas les soldes actifs du Pi. Le solde de Lucia
est préparé par l'API T02 uniquement dans ces données de test. Ces opérations
initiales sont distinctes du paiement à vérifier.

`compte_rendu.jsonl` conserve les phases, montants, soldes de test, numéro,
mode RFID demandé et bilan final, accompagné des journaux T02/T04/T12 dans le
même dossier. Un chemin existant ou le dossier actif est refusé. Aucun fichier
n'est ajouté dans les données actives ou dans le dépôt par le lancement.

## Vérification exécutée

Environnement PC Linux, Python 3.12, PyQt6 6.12.1, python-can 4.6.1 :

- 263 essais existants T02/T03/T04/T11/T12 et Qt : réussis, aucun ignoré.
- 162 essais complémentaires T01/T03/T05/T06/T12/T13 : réussis, aucun ignoré.
- 14 nouveaux essais d'intégration de ce banc : réussis, aucun ignoré.

Commande des nouveaux essais, **PC ou Pi, sans matériel** :

```bash
QT_QPA_PLATFORM=offscreen ~/.venvs/esa-t13/bin/python -B -m unittest discover \
  -s prog/tests -p 'test_t12_integration_paiement_reel.py' -q
```

Le nom « paiement réel » désigne le code T04 livré ; les cartes et le matériel
restent simulés dans ces tests automatisés.

## Essais matériels rapportés le 2 décembre 2026

Version essayée : `72ac84c6a8da74e86c69abb27efa025a898c8c55`.
Source : deux essais suivis par l'opérateur sur le Pi. Le lecteur RFID et le
tactile sont réels ; T04 et la préparation financière T12 utilisent les données
isolées du banc. CAN, STM32, moteurs et rampe restent simulés ; MQTT désactivé.

| Parcours | Résultat observé |
| --- | --- |
| Carte au solde insuffisant présentée deux fois | Deux refus, aucun débit partiel |
| Autre carte pouvant payer la totalité | Un paiement intégral accepté |
| Carte retirée puis représentée après paiement | Aucun second débit ; représentation confirmée par l'opérateur |
| Fenêtre laissée sans présentation de carte | Passage à `EXPIRE`, aucun débit |
| Nouvelle demande du même billet dans le même lancement | Montant recalculé à la hausse, facturation poursuivie |
| Annulation de cette nouvelle demande | Passage à `ANNULE`, aucun débit |

Les deux essais se terminent sans clôture, conformément au périmètre du banc.
Les traces du terminal ne sont pas horodatées : elles ne mesurent pas à elles
seules une durée exacte de 60 s. Cette durée est vérifiée dans les tests
automatisés ; le scénario opérateur demandait d'attendre 65 s.

Cette synthèse publique ne reproduit pas les numéros de billet, identifiants
RFID, valeurs de comptes ni emplacements des rapports propres aux essais.
Les fichiers détaillés restent sur le Pi de l'opérateur.

### Prochaine intégration

Le jalon financier est essayé sur matériel dans ces deux parcours. La branche
est destinée à une PR de banc et de validation ; elle ne rend pas T12 mécanique
opérationnel dans l'application principale.

- Raccorder ensuite la supervision T13 et les partenaires réels selon les
  interverrouillages ; ce banc n'active pas l'assemblage de production.
- Demande opérateur à réaliser à la fin : ouverture automatique de l'application
  principale en plein écran au démarrage du Pi, après ouverture de la session
  graphique. État initial `HORS_SERVICE`, sans reprise mécanique automatique.
  Ce démarrage automatique n'est pas encore configuré.

## Sources

- Essai matériel : transcription du terminal et confirmation de représentation
  du badge fournies par l'opérateur le 2 décembre 2026.
- [Installation GPIO Zero](https://gpiozero.readthedocs.io/en/stable/installing.html),
  [sélection de l'affichage Wayland](https://wayland.freedesktop.org/docs/html/apb.html).

- [Livraison T04](T04_FACTURATION.md), [facturation](modules/facturation.py),
  [fabrique T04](application/integration_t04.py).
- [Services T01](interface/src/hardware/services.py),
  [mode de simulation T01](interface/src/hardware/simulation.py),
  [raccords T03/T11 vers T04](interface/src/hardware/raccordements.py).
- [Préparation financière T12](modules/demande_retrait.py),
  [assemblage normal T12](application/integration_t12.py).
- [Tests du banc](../tests/test_t12_integration_paiement_reel.py).
