# Validation logicielle — 3 décembre 2026

Adaptation et intégration : Sedrick Noiseux.

Base réunie : `main` à `91feb46beb03dd06975e2a1d23942e4aa3130095`
et `integration-t12-peripheriques` à `761fe5b51bbee17ae2470125e4fe56bc8b5d3a0f`.

Environnement : Linux x86_64, Python 3.12.16, Qt 6 via PyQt6, python-can
en bus virtuel et broker Mosquitto 2.0.22 local. RFID, I2C, servo, IR et STM32
sont des doubles explicites dans ces essais. Aucun périphérique du Pi n'est
accessible depuis cet environnement.

## Vérifications de la finalisation

- Voiture stationnée, fermeture puis relancement : même billet, même solde,
  place occupée, retour hors service sans mouvement.
- Retrait après ce redémarrage : un seul paiement et une seule clôture.
- Second relancement après clôture : place libre et solde débité conservés.
- Dépôt interrompu : transaction préservée, place en défaut et arrêt verrouillé.
- Paiement déjà validé avant interruption du retrait : débit conservé, aucune
  clôture fictive et aucune reprise mécanique automatique.
- Fichier financier disparu : refus de démarrage, pas de recréation de soldes
  à partir du modèle initial.
- Deux applications sur les mêmes données : second accès refusé.
- Import d'une ancienne session : copie des journaux, source intacte,
  distinction entre dépôts terminés et dépôts sans preuve de fin.
- Réinstallation : données et configuration MQTT conservées; version stable
  réutilisée; un seul lanceur de session.
- CAN déjà actif à 500 kbit/s : aucune descente du lien ni reconfiguration.
  Mauvais débit sur un lien actif : refus. Lien inactif : configuration 500 kbit/s.
- Panneau opérateur intégré : inspection graphique à 1024 × 600, contrôles
  accessibles dans la même fenêtre, sans agrandir l'application.
- Syntaxe Python et Bash, `git diff --check` et dépendances Python cohérentes.

Les sept essais dédiés de reprise ont passé sur le code final. Les essais
d'installation s'exécutent sans sudo avec commandes système capturées.
Les essais d'intégration utilisent le vrai transport MQTT vers le broker local.

La suite principale a terminé avec **651 tests réussis et 174 sous-tests réussis**.
Huit essais broker sont désactivés par défaut et nécessitent le drapeau explicite
`ESA_TEST_BROKER=1`; ils ont ensuite tous réussi (**8/8**). Avec les sept essais
de reprise, cela donne **666 tests réussis**, sans essai laissé de côté parmi
ces suites. Les résultats ne valent pas validation des moteurs ou du boot matériel.

## Reproduire

Après installation des dépendances de test et de Mosquitto :

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q prog/tests --ignore=prog/tests/test_borne_persistante.py
QT_QPA_PLATFORM=offscreen python -m pytest -q prog/tests/test_borne_persistante.py -k 'TestsJournal or TestsBornePersistante'
ESA_TEST_BROKER=1 QT_QPA_PLATFORM=offscreen python -m pytest -q prog/tests/test_t13_broker.py prog/tests/test_t13_service_broker.py
```

Si Mosquitto n'est pas dans le PATH, définir `ESA_TEST_MOSQUITTO` avec son
chemin. Cette variable de test n'est pas nécessaire sur le Pi; la borne utilise
toujours le broker configuré par l'équipe.

## Reste à confirmer sur le montage

Installation avec les privilèges système, ouverture de session automatique,
apparition de la fenêtre après redémarrage, réouverture du RFID/CAN/I2C et reprise
d'une voiture stationnée réelle. Les essais moteurs restent ultérieurs.
Un redémarrage logiciel réussi n'est pas une validation contre toute coupure
d'alimentation pendant une écriture sur carte SD.
