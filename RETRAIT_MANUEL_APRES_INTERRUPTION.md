# Clôturer un retrait payé après récupération manuelle

Adaptation et intégration : **Sedrick Noiseux**, 3 décembre 2026.

Le billet **355883**, place **2**, est signalé `INTERROMPU` après redémarrage.
Son dernier journal indique « Arrêt demandé » et les indicateurs IR sont faux.
Sedrick a confirmé : **voiture retirée, place 2 et fourche vides**.
Le correctif de prise `39e7724` est déjà installé sur sa branche.

## Résultat attendu

Le nouveau mode explicite `--retrait-manuel` permet la clôture financière et
logique après récupération manuelle de la voiture. Il ne suppose plus une
libération détectée par IR avant l'arrêt. Les valeurs IR et le motif historique
restent inchangés ; une trace distincte atteste la récupération par l'opérateur.

Avant toute écriture, l'outil exige : application fermée, retrait interrompu,
association exacte billet/place/retrait, paiement intégral confirmé et preuves
de paiement identiques dans T04 et T12. Un paiement incertain est refusé.
L'application doit rester fermée jusqu'à la fin de la commande.

L'outil sauvegarde les données, appelle la clôture idempotente T04, puis rapproche
les journaux mécaniques, de demande et de libération. Il ne touche pas aux comptes,
aux opérations de débit ni à l'arrêt verrouillé. Il n'ouvre aucun transport et
ne commande aucun moteur. Une reprise explicite après une coupure ne refacture
pas le véhicule et ne crée pas une deuxième clôture.

Le mode historique, sans `--retrait-manuel`, reste limité à l'ancien délai IR de
sortie. Une intervention commencée dans un mode ne peut pas changer de nature.

## PC

Télécharger `ESA_cloture_retrait_manuel_Sedrick.zip` dans `~/Downloads` :

```bash
unzip ~/Downloads/ESA_cloture_retrait_manuel_Sedrick.zip -d ~/Downloads &&
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git bundle verify "$HOME/Downloads/ESA_cloture_retrait_manuel_Sedrick/cloture-retrait-manuel.bundle" &&
git fetch "$HOME/Downloads/ESA_cloture_retrait_manuel_Sedrick/cloture-retrait-manuel.bundle" integration-moteurs-reels &&
git merge --ff-only FETCH_HEAD &&
git push origin integration-moteurs-reels
```

Le bundle nécessite `39e7724`. Si Git refuse, conserver le message et les fichiers
locaux : aucune réécriture forcée de branche n'est nécessaire.

## Pi — application fermée

Pour le véhicule déjà retiré manuellement selon la confirmation ci-dessus :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git pull --ff-only origin integration-moteurs-reels &&
PYTHONPATH=prog/rpi python3 -m outils.resoudre_sortie_operateur \
  --transaction 355883 --place 2 --retrait-manuel \
  --appliquer --confirmer-vehicule-retire &&
bash installer-pi.sh --moteurs-reels
```

Attendre `"etape": "TERMINE"` et `"applique": true`, puis la réussite de l'installation.
Si l'outil refuse, garder le message sans changer manuellement les bases.
Le chemin de la sauvegarde est affiché. Le même appel peut être répété après une
coupure, toujours avec la voiture retirée et la borne fermée.

Relancer ensuite depuis le bureau du Pi :

```bash
~/.local/share/esa/demarrer-borne.sh --operateur
```

Dans le panneau opérateur : fermer la barrière et vérifier sa fermeture, confirmer
la rampe libre, puis vérifier **plateau orienté sur 0, fourche vide et trajet libre**
avant de demander le référencement. Le STM32 doit aussi annoncer rotation 0.
Attendre **Références CAN confirmées**, puis PC : **Réinitialiser → Remettre en service**.
Le référencement peut provoquer un mouvement. Le nouveau code du Haut effectue
également un Home à son reset ; ne pas utiliser un reset pour masquer une mauvaise
orientation du plateau.

Un nouvel essai utilise un nouveau dépôt et son nouveau billet. Le billet 355883
reste clôturé avec son paiement initial. Le parcours et les boutons opérateur sont
décrits dans [VERSION_MOTEURS.md](VERSION_MOTEURS.md).

## Validation et sources

**60 tests réussis** sur les deux modes de résolution et la facturation T04,
avec données synthétiques et vrais modules métier. Vérifications : preuves de
paiement, sauvegarde, conservation des comptes et des indicateurs IR, clôture unique,
reprise après coupure, refus si borne ouverte ou autre résolution commencée,
restauration de la place logique et invocation exacte des nouveaux arguments CLI.

La commande n'a pas été exécutée ici sur les données réelles du Pi.

- Source de l'intervention : journal fourni par Sedrick pour le billet 355883 et
  sa confirmation explicite de retrait du véhicule.
- Outil : `prog/rpi/outils/resoudre_sortie_operateur.py`.
- Facturation : `prog/rpi/modules/facturation.py`, méthode `cloturer_sortie`.
- Tests : `prog/tests/test_resolution_retrait_manuel.py`,
  `prog/tests/test_resolution_sortie_operateur.py`, `prog/tests/test_t04_facturation.py`.
