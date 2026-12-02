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
| T01 | Vraie fenêtre tactile et vrai travailleur Qt | Parcours automatisé sur PC ; écran/tactile du Pi à essayer |
| T02 | Vrais comptes CSV et garde RFID | Tests automatisés ; lecteur réel seulement avec `--rfid-reel` |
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

**PC : écran et cartes simulées**

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_integration_paiement.py --fenetre
```

**Raspberry Pi : écran tactile et lecteur RFID réels**

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_integration_paiement.py --rfid-reel
```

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
d'environ 2,00 $ et augmente avec le temps jusqu'au gel.

1. Sur le tactile, choisir **Récupérer** et entrer le numéro affiché dans le terminal.
2. Confirmer ; vérifier le montant affiché et l'ouverture de la fenêtre de 60 s.
3. Présenter Lucia puis la retirer : ce compte de test a 1,00 $, le paiement
   doit être refusé sans débit partiel.
4. Avant l'échéance, présenter Jason : le compte modèle a 20,00 $ et doit payer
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
restent simulés dans ces tests automatisés. L'essai avec les badges et l’écran tactile du Pi n'a pas encore été réalisé pour ce jalon.

## Sources

- [Livraison T04](T04_FACTURATION.md), [facturation](modules/facturation.py),
  [fabrique T04](application/integration_t04.py).
- [Services T01](interface/src/hardware/services.py),
  [mode de simulation T01](interface/src/hardware/simulation.py),
  [raccords T03/T11 vers T04](interface/src/hardware/raccordements.py).
- [Préparation financière T12](modules/demande_retrait.py),
  [assemblage normal T12](application/integration_t12.py).
- [Tests du banc](../tests/test_t12_integration_paiement_reel.py).
