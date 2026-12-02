# T04 — Transactions et facturation

Responsable : William MacDonald. Module : [`modules/facturation.py`](modules/facturation.py),
classe `FacturationT04`. Pages Qt : [`interface/qt/pages_facturation.py`](interface/qt/pages_facturation.py).

## Ce que fait T04

| Règle (document maître v0.5) | Comment |
| --- | --- |
| Numéro unique à six chiffres, lié à une place, un billet et la carte initiale | `creer_transaction(place, id_uart)` ; tiré au hasard entre 100000 et 999999, jamais réutilisé ; une place ne peut avoir qu'une transaction active |
| États réservation, stationnement, paiement, retrait, clôture | `EtatTransaction` : `RESERVATION`, `STATIONNEMENT`, `PAIEMENT`, `RETRAIT`, `CLOTUREE` (+ `ANNULEE`, `INCERTAIN`) |
| Facturation démarrée une seule fois à la confirmation IR de T11 | `demarrer_facturation(numero, horodatage)` ; un second appel ne change rien |
| Coût en centimes, par minute commencée, tarif configurable | `calculer_montant(durée, tarif)` ; `definir_tarif()` ; chaque transaction garde le tarif de sa création (celui affiché au dépôt) |
| Montant figé 60 s ; débit intégral sur une seule carte ; autre carte permise | `figer_montant()` ; après un refus, nouvelle tentative T02 avec le même montant et la même échéance |
| Expiration : annuler et recalculer depuis l'heure initiale, sans minute gratuite | à 60,000 s la carte n'est plus admise ; la demande suivante recalcule depuis le dépôt |
| Récupération seulement après paiement complet | `PAYE` exige un reçu T02 `PAIE` du montant exact, validé dans `[ouverture, ouverture + 60 s[` |
| Clôture seulement après le retrait confirmé par T12 | `cloturer_sortie()` ; même ID = même reçu, une seule clôture |
| Persistance, sans double débit ni double clôture | base SQLite `transactions_t04.sqlite3` à côté de `comptes.csv`, écrite avant chaque demande à T02 |

## Raccordement (rien d'autre à modifier)

| Partenaire | Appel | Où |
| --- | --- | --- |
| Borne / T02 | `creer_module_t04(borne)` puis `t04.actualiser()` à chaque passage | `application/integration_t04.py` (déjà appelé par `main.py` et `pont_t02.py`) |
| T03 | `raccordements.creer_transaction(place, id_uart)` → `t04.creer_transaction` | `interface/src/hardware/raccordements.py` |
| T11 | `raccordements.facturation(numero, horodatage)` → `t04.demarrer_facturation` | idem |
| T12 | `identifier_transaction`, `figer_montant`, `consulter_retrait`, `annuler_retrait`, `avant_presentation`, `apres_presentation`, `cloturer_sortie`, `consulter_sortie` | contrats `api/retrait.py` et `api/mecanique_retrait.py` |
| T05 / T13 | `donnees_billet(numero)`, `lister_transactions()`, `lire_evenements()` | lecture seule |

T04 est le **seul consommateur** de `lire_resultats_paiement()`. Ses méthodes sont protégées
par un verrou : T03/T11 (fil de l'interface) et la borne/T12 (travailleur Qt) peuvent
l'appeler.

## Temps et redémarrage

- Les durées facturées utilisent l'heure murale (`time.time`, même horloge que le
  `datetime.now()` de T11). La fenêtre de 60 s utilise l'horloge monotone du processus,
  comme l'exige le contrat T12.
- Une fenêtre ouverte avant un redémarrage n'est **jamais reprise** : T04 relit le journal T02.
  Sans débit, la fenêtre est fermée (`EXPIRE`) et la transaction revient en stationnement.
  Avec un débit, la preuve « dans le délai » est perdue : la transaction passe `INCERTAIN`
  et tout nouveau débit est refusé (intervention requise).
- Limite : si l'horloge du Pi recule (pas d'heure réseau ni de pile RTC), la durée
  ne devient jamais négative, mais elle peut être sous-estimée.

## Essais (PC Linux ou Pi, sans matériel)

```bash
python3 -B prog/rpi/outils/demo_facturation_t04.py
PYTHONPATH=prog/tests:prog/rpi:prog QT_QPA_PLATFORM=offscreen python3 -B -m unittest \
  test_t04_facturation test_t04_pages test_interface_t04 test_t12_paiement \
  test_t12_raccordement test_comptes_transactions test_t11_depot test_t03_reservation -v
```

`test_t04_facturation.py` (40 essais) suit la démonstration individuelle : création unique,
début de facturation, durée connue, paiement valide ou insuffisant, deuxième carte,
expiration et recalcul, absence de double débit, redémarrage et clôture unique. Il utilise
le vrai T02 (comptes CSV temporaires), le vrai `GestionDemandeRetrait` de T12, le vrai T03
et les points de raccordement de T01. `test_t04_pages.py` (4 essais) vérifie les pages Qt.

Comme pour T02, le stockage des comptes utilise `fcntl` : lancer les essais sous Linux
(PC, WSL ou Pi), pas directement sous Windows.

## Ce qui reste hors de T04

- `integration_t12.creer_module_t12()` (T12) refuse encore tout retrait tant que la sécurité,
  la table IR et T13 ne sont pas assemblés : aucun paiement n'est donc demandé en vrai pour
  l'instant, même avec T04 actif.
- `modules/reservation.py` (T03) affiche encore sa constante `TARIF_CENTIMES_PAR_MINUTE = 10` ;
  T03 peut la remplacer par `integration_t04.module_actif().tarif_centimes_par_minute`.
- Les pages `PageTarification` et `PagePaiement` sont prêtes ; leur place dans la navigation
  est à décider avec T01 (l'écran de récupération actuel affiche déjà le montant).
