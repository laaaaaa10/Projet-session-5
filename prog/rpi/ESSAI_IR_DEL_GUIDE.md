# Parcours guidé des places IR et DEL

Base : main `0b4eb432b047a6f0560a37efc8e2678d33361f63`, 1er décembre 2026.
Outil autonome : `outils/essai_ir_del_guide.py`. Il complète le banc libre sans
modifier T06, T07, T12, le transport CAN ou l'application principale.

## État de validation

| Niveau | État |
| --- | --- |
| Développé | Guide interactif de 14 places, relevé des indices IR et rapport JSON. |
| Testé en simulation | 27 tests Python, transport CAN et horloge simulés, dont un parcours console complet. Aucun firmware C ni pilote matériel exécuté par ces tests. |
| Testé sur matériel | Le 1er décembre 2026, l'opérateur rapporte 14/14 correspondances conformes sur le montage d'essai, par cycles IR et confirmations visuelles. Voir le compte rendu ci-dessous. |
| Raccordé à l'application principale | Non. Aucun modèle de stationnement, paiement ni mouvement modifié. |

T06 fournit la présence physique ; T07 exécute les consignes DEL. Les couleurs
ci-dessous sont celles du banc uniquement. Elles ne constituent pas la politique
de signalisation de l'application : une place logique occupée par T12 ne se
libère pas au premier changement IR.

## Essai matériel rapporté le 1er décembre 2026

Source : bilan du guide copié par l'opérateur après exécution sur le Raspberry Pi.
Version livrée du guide : `1f9cbb400f94affda8339cd63b0ece46b056646c`.
Le terminal annonce le rapport local
`/home/etudiant/esa-essais/ir-del-guide-20261201-125421-67adfc6b.json` ;
ce fichier JSON n'a pas été importé ni relu pour ce compte rendu.

- Les 14 places CAN ont un résultat final `CONFORME` ; aucune place restante.
- Chaque DEL CAN 1 à 14 correspond à l'indice IR 0 à 13 respectivement.
- Le bilan du guide confirme un cycle présence/absence stable et les
  confirmations visuelles de l'opérateur pour chaque place.
- Tous les repères physiques sont « non renseigné » : les emplacements
  géométriques (étage, angle, position mécanique) ne sont pas cartographiés ici.

Résultat terminal : « 14/14 correspondances attendues confirmées par cycle IR
et déclaration visuelle. »

Cela valide le parcours IR/DEL des places sur le montage testé. Cela ne valide
ni le détecteur de rampe, ni les mouvements T08/T09/T10, ni le paiement T04,
ni une séquence T12 complète, ni la signalisation dans l'application principale.
La version du firmware flashé n'est pas identifiée dans le bilan fourni.
Le résultat concerne le montage utilisé pendant cet essai.

## Préparation sur le Raspberry Pi

Garder le montage et le firmware d'essai actuels. Bas fournit les 14 IR et les
DEL 1–7 ; Borne fournit les DEL 8–14. Les deux doivent émettre leurs heartbeats.
Le Haut et le détecteur isolé de rampe ne sont pas utilisés. Aucun branchement
supplémentaire n'est demandé.

Arrêter l'application Pi, l'ancien banc IR/DEL et les démos STM32 concurrentes
(`demo on`, `hb on`, `disco`). Retirer les voitures des 14 places et n'en garder
qu'une pour l'essai. Le guide doit être le seul émetteur de consignes.

Depuis la racine du dépôt ou du worktree contenant cette branche :

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_ir_del_guide.py
```

Pour reprendre seulement certaines places, dans l'ordre indiqué :

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_ir_del_guide.py --places 3,4,5,6,8,10,11,12,13,14
```

L'intensité par défaut est 20 %. L'option `--intensite 10` la réduit à 10 %.

## Ce que l'opérateur voit

Le guide éteint les 14 témoins, attend les réponses T07, puis exige 3 secondes
sans voiture détectée avant de sélectionner une place. Les autres témoins de
place restent éteints. L'éclairage général des étages n'est pas commandé.

1. **REPÉRER** : une DEL clignote en bleu. La repérer sans poser la voiture,
   puis taper `o` et Entrée. Un repère libre peut être ajouté, par exemple
   `o étage du haut près du poteau`. Si aucune DEL ou plusieurs DEL clignotent,
   répondre `n` et noter le problème.
2. **POSER** : placer une voiture sur la place indiquée. Le guide affiche
   l'indice IR réellement observé et demande le rouge. Garder la voiture
   immobile pendant les 3 secondes affichées.
3. **RETIRER** : vérifier que la même DEL est rouge, puis retirer la voiture
   lorsque le texte le demande. Attendre 3 secondes d'absence stable ; le
   guide demande alors le vert.
4. **CONFIRMER** : vérifier que la même DEL a fait bleu, rouge puis vert et
   qu'elle indique bien la place testée. Taper `o` et Entrée pour confirmer,
   ou `n remarque` si le résultat est incorrect. Le guide éteint cette DEL
   avant de passer à la suivante.

| Saisie suivie d'Entrée | Effet |
| --- | --- |
| `o` | Confirme uniquement l'étape de repérage ou la vérification finale. |
| `o repère physique` | Au repérage, conserve aussi une description de l'emplacement. |
| `n remarque` | Enregistre une vérification visuelle non confirmée et passe. |
| `p raison` | Passe la place sans la déclarer conforme. |
| `r` | Recommence la place actuelle après retrait de la voiture. |
| `i` ou `?` | Réaffiche l'instruction actuelle. |
| `q` ou Ctrl+C | Arrête et conserve le bilan partiel. |

La saisie clavier n'interrompt pas la surveillance CAN. Chaque étape a un délai
maximal de 180 secondes. Une saisie déjà reçue pour une étape précédente n'est
pas réutilisée pour confirmer la suivante.

## Résultat et limites de la correspondance

La correspondance candidate du banc de William est **indice IR = place CAN − 1**.
Le guide relève le détecteur qui change réellement ; il ne suppose pas que la
cible commande ce détecteur. Un indice différent est conservé comme
`ECART_A_VALIDER`. Si plusieurs indices changent pendant un cycle, il faut
recommencer ou passer. Si deux DEL sont finalement associées au même indice,
les deux résultats deviennent `AMBIGU_IR_REUTILISE`.

`CONFORME` exige le cycle présence/absence stable, les réponses T07 corrélées,
la correspondance candidate et les deux confirmations de l'opérateur. Une
réponse T07 seule ne prouve ni la lumière ni la position physique : les
confirmations visuelles restent déclaratives. Aucun résultat n'installe une
nouvelle table de correspondance dans le projet.

Un nouveau rapport JSON est enregistré dans `~/esa-essais/`, à chaque changement
d'étape ou IR et à la fin. Son chemin est affiché dans le terminal. Il conserve
les places demandées, indices observés, repères physiques, confirmations,
changements IR, résultat partiel, heure de début UTC et SHA-256 du script.
L'option `--rapport nouveau-fichier.json` permet de choisir un chemin ; un
fichier existant est refusé avant de démarrer le CAN.

Sorties du programme : 0 = toutes les places demandées conformes ; 1 = défaut
ou échec d'enregistrement ; 2 = arrêt opérateur, place passée ou résultat à
vérifier. Une fin normale confirme l'extinction des 14 témoins. Après un arrêt
anticipé, les DEL peuvent garder leur dernière consigne.

## Contrat CAN et arrêt

Seuls `0x302 [01]` (lecture IR Bas) et `0x340` (témoin de place) sont émis.
Aucun heartbeat Pi, ordre moteur, GPIO, éclairage général, commande de rampe,
réarmement, paiement ou message MQTT n'est envoyé.

Une commande DEL à la fois, extinction de l'ancienne cible avant allumage de
la suivante, réponse `0x341` pour 1–7 ou `0x342` pour 8–14, séquence et place
corrélées. Pas de retransmission ni de réutilisation des 254 séquences pendant
une exécution.

Le guide s'arrête sans nouvel envoi sur arrêt/défaut CAN, autre émetteur,
heartbeat Bas/Borne absent ou perdu pendant 1,5 s, état IR invalide ou
contradictoire, compteur discontinu, lecture IR sans réponse sous 1 s,
réponse DEL absente/refusée/tardive au-delà de 500 ms, ou saturation de file.
Les lectures IR complètes sont demandées toutes les 2 s. Les compteurs IR et
heartbeat acceptent leur bouclage normal ; une répétition de heartbeat ne
rafraîchit pas la preuve de vie.

Les temps sont ceux de réception côté Pi. Le protocole IR n'a ni identifiant
de requête ni horodatage d'acquisition ; les identifiants courts DEL peuvent
également se répéter entre deux exécutions. Ce banc ne fournit donc pas une
preuve absolue de fraîcheur et ne commande pas l'arrêt de moteurs concurrents.

## Vérification reproductible sur PC, sans matériel

```bash
~/.venvs/esa-t13/bin/python -B -m unittest discover -s prog/tests -p 'test_t12_ir_del_guide.py' -q
```

27 tests couvrent le parcours des 14 places, un ordre inversé, les écarts et
associations ambiguës, la stabilité présence/absence, les confirmations
opérateur, les délais et pertes de communication, les arrêts, le journal et
un parcours complet du point d'entrée console avec transport simulé.

## Sources

- [Banc libre existant](ESSAI_IR_DEL.md) et [son code](outils/essai_ir_del.py).
- [Transport ServiceCAN](communications/can_bus.py), réutilisé sans modification.
- [Contrat T07](../stm32_bas/Core/Inc/t07_del.h) et
  [implémentation T07](../stm32_bas/Core/Src/t07_del.c).
- [Montage Bas/Borne de William](../tests/t06/essai_t06_t07_deux_noeuds_2026-11-26.md).
- [Tests du guide](../tests/test_t12_ir_del_guide.py).
