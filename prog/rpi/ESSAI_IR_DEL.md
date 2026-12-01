# Essai matériel IR -> DEL des places (T06/T07)

Base examinée : 7550e8a1b8b842d119102fc20282de23037da6f2, le 1er décembre 2026.
Outil autonome de banc : outils/essai_ir_del.py. Aucun changement de firmware,
de T12, de comptes, de réservations ou d'interface graphique.

## Portée et responsabilités

- Développé : banc Pi qui emploie le ServiceCAN existant.
- Vérifié en simulation : 14 présences puis absences, 42 réponses DEL corrélées,
  doublons sans rejeu, IR absent/invalide/discontinu, réponse DEL absente/refusée/tardive,
  autre émetteur, heartbeat perdu, arrêt/défaut et épuisement des séquences.
  Horloge, transport et réponses des STM32 simulés : aucun pilote matériel exercé.
- Testé sur matériel : cet outil n'a pas encore été exécuté sur la maquette.
- Application principale : aucun raccordement ; le code est uniquement un outil de banc.

T06 fournit l'occupation physique. T07 exécute les couleurs. Pour cet essai seulement,
rouge signifie présence et vert absence. Le fonctionnement normal doit conserver
la distinction entre présence physique et état logique : une place reste occupée
pendant T12 jusqu'à la clôture T04.

Répartition du firmware d'essai de William :
- Bas : IR des deux PCB-04 ; témoins des places CAN 1-7, réponse 0x341.
- Borne : témoins des places CAN 8-14, réponse 0x342.
- Haut et détecteur isolé de rampe : non utilisés par cet essai.

La correspondance candidate est indice IR 0-13 -> place CAN 1-14. Elle vient du
banc de William, pas d'un relevé complet de notre maquette. Ne pas l'installer
comme table de production avant vérification physique et accord de l'équipe.

## Exécuter sur le Raspberry Pi

Utiliser le montage d'essai déjà alimenté et son firmware actuel. L'application
principale du Pi et les autres émetteurs de commandes doivent être arrêtés.
Ne pas lancer en parallèle le faux RPi de William : demo on, hb on ou disco.

Depuis la racine de la branche :

~~~bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_ir_del.py --duree 600
~~~

Le programme requiert les heartbeats du Bas et de la Borne. Il demande un état
complet valide au Bas, puis initialise les 14 témoins à 20 % et attend chaque
réponse avant la commande suivante. Le Haut n'est pas un prérequis.

1. Attendre « 14 consignes DEL confirmées par T07 ».
2. Utiliser une seule voiture ; commencer par dégager les autres places.
3. Poser la voiture sur une place, attendre 3 s : vérifier que la DEL de cette
   place passe au rouge, noter son indice IR et son numéro CAN affichés.
4. Retirer la voiture, attendre 3 s : la même DEL doit revenir au vert.
5. Recommencer pour chaque place. Noter l'emplacement physique et tout écart,
   sans déduire le numéro physique de la seule ligne CAN.
6. Ctrl+C termine le banc et affiche les cycles IR observés. Les DEL gardent
   leur dernière consigne ; leur couleur ne suit plus les détecteurs après la fin.

Une réponse APPLIQUE signifie que T07 a reçu la consigne. Elle ne prouve pas que
la bonne DEL s'est allumée : l'observation visuelle est indispensable. Les cycles
présence/absence du bilan ne sont donc pas une certification de la cartographie.

## Comportement du banc

Seules les trames suivantes sont émises :
- 0x302 [01] : état IR Bas, au démarrage puis toutes les 2 secondes ;
- 0x340 : une consigne de témoin à la fois, sans clignotement.

Aucun heartbeat RPi, ordre moteur, réarmement, arrêt mécanique, commande de rampe,
éclairage général, paiement ou changement de modèle de stationnement n'est émis.

Arrêt du programme sur état IR non fiable/mal formé, compteur discontinu, état
complet contradictoire, perte de heartbeat de 1,5 s, absence de réponse IR sous
1 s, réponse DEL refusée/absente/tardive au-delà de 500 ms, file saturée,
arrêt/défaut CAN ou autre émetteur (heartbeat RPi, moteur, DEL, éclairage, disco).
Aucune nouvelle commande n'est envoyée après détection ; les consignes déjà
envoyées peuvent rester affichées. Le banc ne commande pas l'arrêt des moteurs.

Il n'y a ni retransmission ni recyclage des 254 séquences disponibles pendant
une exécution. Le compteur IR 8 bits accepte son bouclage normal. Les délais
mesurés sont ceux de réception côté Pi, pas la latence physique des capteurs.
Le protocole ne fournit pas de numéro de requête ni d'horodatage d'acquisition
pour l'état IR ; cette limite ne doit pas être présentée comme une preuve de
fraîcheur absolue. Un acquittement d'une précédente exécution reste également
limité par les identifiants courts du protocole.

## Observations déjà fournies par l'opérateur (avant cet outil)

- Pi can0 actif à 500 kbit/s, puis heartbeats 0x041/0x042/0x043 reçus.
- 0x302 [01] -> 0x301 [00 00 00 01] ; changements de places 0x300 observés.
- Plusieurs indices changent lorsque des voitures sont déplacées sur les deux
  étages ; correspondance complète avec les emplacements physiques non relevée.
- Commande d'éclairage niveau 2 -> réponse corrélée 0x352 [seq 02 01].
  Le changement lumineux lui-même n'a pas été confirmé dans les résultats fournis.
- Aucun 0x310/0x311 observé lors des lectures Haut.
- L'opérateur a confirmé que le détecteur de la rampe inférieure n'est pas
  raccordé. Son câblage et son firmware restent à fournir par le responsable T06.
  Aucun branchement supplémentaire n'est demandé dans ce banc.

Ces observations ne valident pas un retrait T12 réel.

Sources :
- ../stm32_bas/Core/Src/essai_t06.c : mode demo on et correspondance indice/place ;
- ../stm32_bas/Core/Src/t07_del.c : commandes DEL et réponses par groupe ;
- ../tests/t06/essai_t06_t07_deux_noeuds_2026-11-26.md : montage de William ;
- communications/can_bus.py : transport réutilisé ;
- RACCORDEMENT_T12.md : blocages de l'assemblage réel.
