# Retrait moteurs — confirmation opérateur et résolution du billet 457234

Adaptation et intégration : **Sedrick Noiseux**, 3 décembre 2026.
Les modules et auteurs existants sont conservés. Aucun firmware STM32 n'est modifié.

## Cause confirmée

Le journal du Pi donne, pour le billet **457234**, place **5** :
`DEFAUT`, `place_liberee=true`, `arrivee_sortie=false`, `depart_confirme=false`,
erreur « Présence IR de sortie non confirmée ».

La version initiale démarrait un délai de 30 s après l'abaissement à la sortie,
alors que le bras devait encore se rétracter et l'élévation retourner à 0.
Des mouvements de plus de 40 s avaient été observés. Le délai s'appliquait
également à la confirmation opérateur. Ce journal ne met pas en cause l'IR de Will :
ce profil utilise exclusivement les confirmations locales pour la rampe.

## Correction

- Confirmation de sortie sans échéance humaine dans le profil moteurs/opérateur.
  Le retour se termine, puis l'app attend la présence et le retrait déclarés.
- Aucun événement de présence inventé ; aucune clôture avant les deux confirmations.
- Délais moteurs, acceptation CAN, heartbeats, IR réel de place et arrêts conservés.
- Panneau maintenu visible après une confirmation ou son refus ; motif du défaut affiché
  et ajouté à la trace `ETAT` du compte rendu.

## PC — importer le correctif sur la branche actuelle

Télécharger `ESA_correctif_retrait_operateur.zip` dans `~/Downloads`, puis :

```bash
unzip ~/Downloads/ESA_correctif_retrait_operateur.zip -d ~/Downloads
cd ~/Projects/Projet-session-5-essai-peripheriques
git switch integration-moteurs-reels &&
git bundle verify "$HOME/Downloads/ESA_correctif_retrait_operateur/correctif-retrait.bundle" &&
git fetch "$HOME/Downloads/ESA_correctif_retrait_operateur/correctif-retrait.bundle" integration-moteurs-reels &&
git merge --ff-only FETCH_HEAD &&
git push origin integration-moteurs-reels
```

Le bundle nécessite la version moteurs `1617d97` déjà installée. Il s'importe même
si la branche est déjà sélectionnée. Si Git refuse, conserver ses modifications
et transmettre le message ; aucune commande forcée n'est nécessaire.
Le patch accompagne le bundle pour consultation : ne pas appliquer les deux.

## Pi — récupérer sans ouvrir l'application

La borne doit rester fermée. La voiture a été retirée, la place 5 et la fourche
sont vides selon la confirmation de l'opérateur.

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques
git switch integration-moteurs-reels &&
git pull --ff-only
```

Diagnostic en lecture seule :

```bash
PYTHONPATH=prog/rpi python3 -m outils.resoudre_sortie_operateur --transaction 457234 --place 5
```

Puis clôture de **ce retrait déjà payé**, uniquement après avoir retiré la voiture
et vérifié la place et la fourche vides :

```bash
PYTHONPATH=prog/rpi python3 -m outils.resoudre_sortie_operateur \
  --transaction 457234 --place 5 --appliquer --confirmer-sortie-manuelle &&
bash installer-pi.sh --moteurs-reels
```

L'outil refuse une application encore ouverte, un autre défaut ou un paiement
incertain. Il vérifie l'association billet/place/retrait/reçu de paiement.
Il sauvegarde les données dans un sous-dossier `sauvegardes/retrait-457234-*`,
utilise la clôture idempotente du propriétaire T04 et rapproche les journaux T12.
Il conserve le défaut et les anciennes confirmations manquantes dans l'historique,
avec une trace distincte de résolution manuelle. Il ne rejoue ni paiement ni mouvement
et ne réarme pas le service. Une coupure peut nécessiter de relancer explicitement
la même commande ; le même reçu T04 empêche une seconde clôture.

Après le succès de la commande et de l'installation :

```bash
~/.local/share/esa/demarrer-borne.sh --operateur
```

## Reprendre l'essai

1. Fermer la barrière et confirmer la rampe libre.
2. Vérifier l'orientation réelle 0, la fourche vide et le trajet libre. Choisir
   **Référencer les moteurs** : cette action provoque le mouvement Home habituel.
3. Attendre les références confirmées ; PC : **Réinitialiser**, puis **Remettre en service**.
4. Faire un nouveau dépôt, puis un retrait depuis l'écran normal.
5. Attendre le retour complet ; choisir **Voiture arrivée en sortie** lorsque la voiture
   est présente. La retirer ensuite et choisir **Voiture retirée**.
6. Vérifier `TERMINE`, la place libre et une seule clôture. Le billet 457234 reste clôturé.

Source du diagnostic : journal SQLite et observations de Sedrick, 3 décembre 2026.
Sources du correctif : `prog/rpi/modules/retrait.py`, `prog/rpi/outils/borne_moteurs.py`,
`prog/rpi/outils/resoudre_sortie_operateur.py`. Tests et limites : `VALIDATION_MOTEURS.md`.
