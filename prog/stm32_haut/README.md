# STM32 HAUT : intégration finale

Notes moteurs : Javier Bolduc. T06/T07 : William MacDonald. Intégration finale :
Sedrick Noiseux, 8 décembre 2026. L'IR MB1 a été flashé et validé par Sedrick
(états 0x311 valides et transitions 0x310). Les tests exécutés et leurs limites
sont dans [VALIDATION_FINALE.md](../../VALIDATION_FINALE.md).
Pour l'installation : [VERSION_FINALE.md](../../VERSION_FINALE.md).

## Mots et numéros (les mêmes que l'équipe)
- Niveau 0 = entrée, niveau 1 = sortie + places 1 à 7, niveau 2 = places 8 à 14.
- Position du plateau 0 à 7 : 0 = face à l'entrée (niveau 0) et à la sortie (niveau 1), 1 à 7 = places. Ancien « parking X » = position 0, ancien « parking 0 à 6 » = positions 1 à 7 (mêmes pas moteur).
- Place 1 à 14 = (niveau - 1) x 7 + position.
- Bras : déployer / rétracter. Ascenseur : soulever / abaisser.

## Intégration (main.c)
```c
ParkingHigh_Init(&hi2c1);                                      // bras, ClickBoard, capteurs de niveau
CanEsa_Init(&hcan1, false);                                    // code de William (voir plus bas)
T07_Init(T07_ConfigDuNoeud(), &hspi1, CanEsa_Envoyer);
Noeud_Init(HAL_GetTick());
ParkingHighCan_Init();                                         // T08 à T10 par CAN (après Noeud_Init)
// Aucun ParkingHigh_Home() au démarrage : initialisation confirmée depuis le PC.
// T06 : PCB-04 MB1/I2C3, S0, P0.3, porteuse PB1/TIM1_CH3N indépendante de TIM3.
// dans while(1) : Noeud_Tache, T06R_Tache, T06F_Tache, T07_Tache,
// CanEsa_Tache, ParkingHigh_Process, ParkingHighCan_Task, puis le bouton bleu
```
- Rien n'est bloquant : `ParkingHigh_Process()` fait avancer le mouvement en cours à chaque tour de boucle. La boucle ne doit jamais attendre (pas de HAL_Delay, pas de while d'attente), sinon les moteurs pas-à-pas font des pas en trop et le heartbeat de William s'arrête.
- Qui fait quoi : l'ordre des étapes d'un dépôt = T11 (Edwin, modules/depot.py + modules/entree.py sur le Pi) ; d'un retrait = T12 (Sedrick, modules/retrait.py) ; ils envoient une commande CAN à la fois. Comment chaque étape bouge les moteurs (capteurs, hauteurs, pas, vitesses, bras, arrêt, Home) = T08 / T09 / T10 = ce code (parking_high.c), exécuté à chaque commande reçue. Les séquences de banc (PrepareStore / Store / Retrieve) sont retirées : leur ordre, validé au banc, est maintenant celui de T11 et T12 (3 déc.).
- Mise sous tension : aucun Home automatique dans l'intégration finale. Le PC demande confirmation (fourche vide, trajet libre, plateau aligné à 0). Le Pi ferme la barrière si l'IR indique libre, puis émet 0x050.
- Bouton bleu B1 (main.c, USER CODE 3) : `ParkingHigh_Home()`, seulement après un arrêt d'urgence (ou redémarrer la carte, ou 0x050 du Pi). Ignoré pendant un mouvement.
- Essai sans l'application complète : `prog/rpi/essais/essai_depot.py` (Edwin) fait un vrai dépôt T11 sur can0 (IR simulé par une case à cocher).

## Commandes (parking_high.c) : les mêmes que celles de T11 / T12 par CAN
Toutes retournent tout de suite : 0 = acceptée, sinon un code de refus. Une seule à la fois. `ParkingHigh_Result()` donne RES_ACCEPTEE (en cours), RES_TERMINEE, RES_INTERROMPUE (arrêt) ou RES_DEFAUT. `ParkingHigh_Read()` donne le niveau, la position, l'état du bras (0 inconnu, 1 rétracté, 2 déployé, 3 en mouvement) et « référencé ».

| Fonction | Commande CAN de l'équipe | Ce que ça fait |
|---|---|---|
| `ParkingHigh_GoToLevel(n)` | ÉLÉVATION DEPLACER (0x100, action 1) | Bras rétracté exigé. Avec une voiture : au-dessus du plancher (capteur dépassé + 1 tour ; si on arrive d'en haut, descend d'abord jusqu'au capteur). Vide : 3 tours sous le capteur. Niveau 0 : descend jusqu'au capteur du bas, puis remonte de 250 demi-pas (toujours : c'est la hauteur de déploiement à l'entrée). |
| `ParkingHigh_Lift()` | ÉLÉVATION SOULEVER (action 3) | Ramassage : monte jusqu'au capteur du niveau, le dépasse, puis 3 tours. Au niveau 0 (entrée) : monte de 5 tours, pour que la voiture quitte la rampe avant de rétracter. Ensuite : « voiture sur la fourche ». |
| `ParkingHigh_Lower()` | ÉLÉVATION ABAISSER (action 4) | Dépose : descend jusqu'au capteur, le dépasse, puis 5 tours (la voiture est posée et le plateau est loin du capteur avant de tourner). Ensuite : fourche vide. |
| `ParkingHigh_GoToPosition(p)` | ROTATION DEPLACER (0x110, action 1) | Bras rétracté exigé. Position 0 à 7 en ligne droite ; impulsions par position définies dans `plan_rotation`. |
| `ParkingHigh_Extend()` / `ParkingHigh_Retract()` | BRAS DEPLOYER / RETRACTER (0x120, actions 1 / 2) | 4500 ms à 80 %. |
| `ParkingHigh_Stop()` | ARRET (action 0) et arrêts 0x001 à 0x004 | Voir « Arrêt ». |
| `ParkingHigh_Home()` | RÉARMEMENT 0x050 (si pas référencé) | Rétracte le bras, position 0, niveau 0 (capteur du bas + 250 demi-pas) ; réarme après un arrêt. |

- Codes de refus : 0x01 bras pas rétracté, 0x02 occupé, 0x03 paramètre invalide (comme le simulateur d'Edwin) ; 0x04 pas référencé (Home d'abord), 0x05 plateau perdu (ces deux-là sont à nous : à confirmer avec le protocole v1.6).
- Hauteurs : la carte sait si la fourche porte une voiture (après soulever = oui, après abaisser = non). C'est ce qui choisit « au-dessus » ou « en dessous » pour `GoToLevel` : rien à changer chez Edwin et Sedrick.
- Dépôt (T11) : billet confirmé -> lectures, bras déployé à l'entrée -> barrière ouverte -> voiture poussée sur la fourche -> barrière fermée -> soulève (5 tours), rétracte, niveau, position, déploie, abaisse, rétracte, position 0, niveau 0. Retrait (T12, ordre_sortie="elevation_rotation") : niveau, position, déploie, soulève, rétracte, niveau 1, position 0, déploie, abaisse, rétracte, niveau 0. Mêmes mouvements de moteur que les anciens Store / Retrieve (traces identiques).
- À l'entrée, c'est « soulever » (5 tours) qui dit à la carte que la voiture est sur la fourche.

## Arrêt (ParkingHigh_Stop)
- Appelable en interruption. Coupe tout de suite les deux moteurs pas-à-pas et freine le bras (`Stepper_EmergencyStop(1U)`, `DriveMotor_EmergencyStop(1U)`). Au tour suivant, `ParkingHigh_Process()` note RES_INTERROMPUE et abandonne le test en cours.
- Ensuite tout est refusé (code 0x04, rien ne bouge) jusqu'à `ParkingHigh_Home()`, qui réarme les moteurs. Aucune reprise automatique. Même chose après un défaut (capteur illisible ou jamais atteint en 120 s).
- Arrêt pendant une rotation : la position du plateau est perdue (pas de capteur), Home refuse (code 0x05). Remettre le plateau à la main sur la position 0, puis reset.

## CAN : T08 / T09 / T10 (parking_high_can.c)
Branché par `Noeud_DefinirObservateur` de William : ses fichiers ne changent pas. Toutes les trames sont traitées dans la boucle principale, rien n'est bloquant.

| Reçu | Réponse | Ce que fait la carte |
|---|---|---|
| 0x100 ÉLÉVATION [seq, action, param] | 0x200 [seq, résultat, niveau, code, référence] (5 octets) | action 1 = `GoToLevel(param)`, 3 = `Lift`, 4 = `Lower`, 2 = lecture, 0 = arrêt |
| 0x110 ROTATION [seq, action, param] | 0x210 [seq, résultat, position, code] (4 octets) | action 1 = `GoToPosition(param)`, 2 = lecture, 0 = arrêt (param 0xFF) |
| 0x120 BRAS [seq, action, param] | 0x220 [seq, résultat, bras, code] (4 octets) | action 1 = `Extend`, 2 = `Retract`, 3 = lecture, 0 = arrêt |
| 0x001 à 0x004 ARRÊT | (aucune) | `ParkingHigh_Stop()` |
| 0x050 RÉARMEMENT [seq, 1] | 0x051 [seq, 1 accepté / 0 refusé, motif] | pas référencé : `ParkingHigh_Home()` (les moteurs bougent) ; déjà référencé : rien |

- Résultat : 0 refusée (+ code), 1 acceptée, 2 terminée, 3 interrompue, 4 défaut. Une commande de mouvement reçoit tout de suite 1 (ou 0 + code), puis 2, 3 ou 4 avec la même séquence quand elle finit. Codes : 0x01 bras pas rétracté, 0x02 occupé, 0x03 invalide (action, paramètre ou trame trop courte), 0x04 pas référencé, 0x05 plateau perdu.
- Lecture : répond tout de suite « terminée » avec la valeur actuelle, même pendant un mouvement (bras = 3 en mouvement). Référence (5e octet de 0x200) : 2 = référencé, 0 = pas référencé (au démarrage, après un arrêt ou un défaut). T12 exige 2, T11 exige différent de 0.
- Arrêt (0x001 à 0x004 ou action 0) : tout s'arrête, la commande en cours reçoit « interrompue », puis tout est refusé (code 0x04) jusqu'au réarmement 0x050. L'action 0 répond « terminée » avec sa propre séquence.
- Motifs de refus du réarmement (0x051, 3e octet) : 1 trame invalide, 2 heartbeat du RPi absent, 3 mouvement ou arrêt en cours, 4 plateau perdu (arrêté pendant une rotation : remettre le plateau à la main sur la position 0, puis reset). Mêmes octets que la Borne de Sedrick (0x053), motifs propres au HAUT.
- Avant le réarmement : regarder la fourche. Home rétracte le bras tout de suite : une voiture à moitié soulevée doit être enlevée à la main avant.
- Perte du RPi (heartbeat 0x040 absent 1,5 s, `Noeud_RpiEnLigne()` de William) PENDANT un mouvement : arrêt, puis 0x001 [4, 7, 1] et 0x010 [7, 1, 2, 0] une seule fois, comme la Borne (0x003 / 0x012) ; réarmement obligatoire. Au repos : rien ne change, la carte reste référencée (redémarrer l'application du Pi ne demande pas de nouveau Home).
- Boîtes d'émission CAN pleines : les réponses attendent dans une file de 8 et partent dans l'ordre au tour suivant.
- Démarrage : pas de Home automatique. 0x050 du Pi (initialisation confirmée depuis le PC) : déjà référencé -> accepté, rien ne bouge ; après un arrêt -> Home.
- Pas de réponse finale pour le Home du réarmement : lire 0x200 (référence 2 = fini).
- Essayé sur PC avec les vrais T11 (depot.py) et T12 (retrait.py) contre parking_high.c + parking_high_can.c et le monde simulé : dépôts places 1, 10, 14 et retrait place 10 complets, trames exactes, arrêts, réarmement, perte du RPi, boîtes pleines.

## Plateau et ascenseur
- Les sources de base dc49afb6 contiennent `ROTATION_STEP_HZ = 80U` et `204U` impulsions par position dans `plan_rotation`. L'installateur final ne remplace pas `parking_high.c` ni `stepper_motor.c` : les valeurs locales de Sedrick restent prioritaires. Ne pas reprendre les anciennes valeurs 30/51 du compte rendu comme calibration du montage actuel.
- Les autres valeurs sont écrites directement dans les appels : vitesses (334 Hz ascenseur avec rampe, 80 % bras) dans `run_phase`, pas et durées (400 = 1 tour, 1200 = 3 tours, 2000 = 5 tours, 204 par position dans cette base, 4500 ms) dans les appels `add_phase` / `plan_above`, timeout des capteurs (120000 ms) dans `run_phase`.
- Ascenseur en demi-pas, `STEPPER_ANTIHORAIRE` = monte. 3 tours = 1200 demi-pas (moteur 1,8°).
- Plateau : vitesse constante du début à la fin (`Stepper_MoveConstant`, sans rampe). Le comptage des impulsions STEP ne mesure pas la position physique : une perte de pas peut décaler le plateau sans défaut CAN. Après un décalage, arrêter la machine, enlever la voiture et réaligner le plateau sur 0 avant le redémarrage et le référencement. Minimum environ 16 Hz (limite logicielle du pilote à 65536 ticks par période, horloge à 1 MHz).
- Plateau (le bras tourne avec) : `STEPPER_ANTIHORAIRE` = 0 -> 1 -> 7, `STEPPER_HORAIRE` = retour. Jamais de passage direct 7 <-> 0, jamais un tour complet (fils du bras). Avant la mise sous tension : plateau aligné à la main sur la position 0.
- Bras = fourche : `DRIVEMOTOR_HORAIRE` = déploie, `DRIVEMOTOR_ANTIHORAIRE` = rétracte, 4500 ms à 80 % (estimé).
- `Stepper_Rotate` / `Stepper_RotateUntil` / `DriveMotor_Move` (bloquantes) restent dans les pilotes pour tes essais moteur par moteur ; parking_high ne s'en sert plus.

## Code de William (T07) sur cette carte
- Copié tel quel de `prog/stm32_bas` (seule différence : fins de ligne CRLF) : `Core/Inc` esa_can.h, esa_can_ids.h, esa_noeud.h, noeud.h, t07_del.h ; `Core/Src` esa_can.c, noeud.c, t07_del.c ; `Drivers/BSP/RgbLedChain` (sa version complète remplace le squelette). Pour une nouvelle version de William : recopier ses fichiers, rien d'autre.
- Le nœud est choisi par le symbole `ESA_NOEUD=ESA_NOEUD_HAUT` (Propriétés du projet > C/C++ Build > Settings > MCU GCC Compiler > Preprocessor, Debug et Release), pas en modifiant esa_noeud.h. S'il manque, main.c ne compile pas (#error).
- Ce que ça fait : heartbeat 0x041 toutes les 500 ms ; surveille le heartbeat du RPi (0x040) ; éclairage du niveau 2 (DEL du dessous de la PCB-03 du haut, blanc modéré au démarrage) ; ambiance des parkings (témoins du dessus, rouge modéré) ; commandes 0x130, réponse 0x352.
- Ajouté pour lui (.ioc à jour) : CAN1 sur PD0 / PD1 (500 kbit/s, interruption RX0) ; PE0 = LED_OE, sortie haute (active le translateur du PCB-11) ; PE3 à l'état haut (accéléromètre de la Discovery désélectionné, comme sur sa carte) ; étiquettes LED_VERTE / LED_ORANGE / LED_ROUGE / LED_BLEUE sur PD12 à PD15 (ses noms). SPI1 était déjà réglé comme chez lui (1,3 MHz). Pas de DMA : son pilote envoie alors en bloquant (moins de 1 ms).
- DEL de la Discovery : LED_BLEUE (PD15) = RPi en ligne. LED_VERTE (PD12) = IN1 du bras en PWM : le clignotement du heartbeat n'y change rien. Ne rien brancher sur P13 pin 3 (PD15).
- Son code tourne pendant les mouvements (plus rien de bloquant) : heartbeat 0x041 toujours envoyé.
- IR de rampe et feu intégrés : PCB-09 via PCB-04 au **MikroBus 1**, S0/P0.3, feu vert P0.1 et rouge P0.2 actifs à zéro. I2C3 PA8/PC9, porteuse PB1 AF1/TIM1_CH3N. Le MikroBus 2 reste utilisé par les capteurs d'étage. Les IR des 14 places sont sur le STM32 BAS. Voir [raccordement rampe](../rpi/INTEGRATION_RAMPE_REELLE.md).

## Branchements
| Élément | Signal | Broche STM32 | Connecteur PCB-12 | Côté carte |
|---|---|---|---|---|
| Rotation | STEP | PA2 (TIM5 CH3) | P11 pin 2 | PCB-01 J3 pin 1 |
| Rotation | DIR | PD2 | raccordement direct à PD2 de la Discovery | entrée DIR de la drive de rotation |
| Hauteur | STEP | PB0 (TIM3 CH3) | P11 pin 4 | PCB-01 J3 pin 1 |
| Hauteur | DIR | PC4 | P11 pin 1 | PCB-01 J3 pin 2 |
| Bras DC | IN1 (PWM) | PD12 (TIM4 CH1) | P13 pin 2 | L298N IN1 |
| Bras DC | IN2 (PWM) | PD13 (TIM4 CH2) | P13 pin 1 | L298N IN2 |
| Masse commune | GND | - | P13 pin 5 | L298N GND |
| CAN | CANH / CANL / GND | PD1 (TX) / PD0 (RX) | P14 pins 1 / 2 / 3 | bus CAN des autres nœuds |
| DEL (PCB-11) | CLOCK / DATA / OE | PA5 / PA7 / PE0 | PMOD SPI (P10) | PCB-11 -> PCB-06 -> PCB-03 du haut |

- CAN : PCB-12 Rev B-02 = bornier P14 (1 CANH, 2 CANL, 3 GND), cavalier J2 = 120 Ω seulement sur les deux nœuds aux bouts du bus. William écrit « P12 / J4 » pour sa carte : vérifier la révision.
- PCB-11 alimenté en 5 V (William : 5 V de labo, environ 2 A max).

## Moteurs pas-à-pas (stepper_motor.c)
- Jeux de broches (STEP / DIR), choisis en haut du .c avec `STEPPER_ROTATION_PINS` (2) et `STEPPER_HEIGHT_PINS` (1) :

| Jeu | STEP | DIR | Note |
|---|---|---|---|
| 0 | PB14 | PC8 | inutilisé ; signalé en panne sur l'ancienne carte de banc |
| 1 | PB0 (TIM3 CH3) | PC4 | hauteur : P11 pin 4 / pin 1 |
| 2 | PA2 (TIM5 CH3) | PD2 | rotation : STEP sur P11 pin 2, DIR en direct sur PD2 |

- Sedrick Noiseux, 8 décembre 2026 : déplacement du DIR de rotation de PB7 vers PD2, déjà configurée `DIR_ROTATION` dans `main.h` et CubeMX. Couper les alimentations avant de déplacer uniquement ce fil ; PB7 ne doit plus être reliée au DIR. STEP PA2, hauteur PB0/PC4, vitesse et nombre de pas sont conservés. Recompiler et reflasher le STM32 Haut ; aucune mise à jour du Pi pour ce changement de broche. Ce changement ne prouve pas que PB7 était défectueuse. Après le précédent essai dans le même sens, réaligner mécaniquement le plateau vide sur le repère 0, hors tension, avant redémarrage et référencement.

- P11 (PMOD UART) : pin 1 = PC4, pin 2 = PA2, pin 3 = PA3, pin 4 = PB0. Les jeux 1 et 2 sont configurés par le .c (rien à faire dans CubeMX). Sur une ancienne carte de banc, PB1, PD2, PB14, PC8 et PB5 avaient été signalées défectueuses : ce constat ne vaut pas pour toutes les cartes. PB1 fonctionne pour la rampe sur le Haut utilisé et testé par Sedrick. Autres broches libres : P9 = PC11 / PA15 (pins 3 et 4), P13 pin 4 = PD14, à changer avec `SET2_DIR_PORT` et `SET2_DIR_PIN` en haut de stepper_motor.c.
- Nombre de pas exact : chaque impulsion de STEP est comptée en interruption (fin d'impulsion, TIM3 = hauteur, TIM5 = rotation) et le moteur s'arrête pile au bon nombre, quelle que soit la vitesse de la boucle. `TIM3_IRQHandler`, `TIM5_IRQHandler` et `TIM8_BRK_TIM12_IRQHandler` sont dans stepper_motor.c : ne pas activer ces interruptions dans CubeMX (doublon à la compilation). Secours : si l'interruption ne venait jamais, le mouvement s'arrête au temps prévu + 1 s.
- Rampe : `STEPPER_START_HZ` (60) et `STEPPER_RAMP_MS` (800), en haut du .c. Si un moteur cale : baisser la fréquence demandée ou `STEPPER_START_HZ`, ou allonger `STEPPER_RAMP_MS`.
- Les drives ont été remplacées sur le montage de Sedrick. Leur référence et leurs réglages matériels ne sont pas identifiés par ce logiciel. Garder le mode de pas et les calibrations actuellement validés ; cette livraison ne règle pas le courant et ne change pas les impulsions moteur.

## Moteur DC du bras (drive_motor.c) : module L298N, canal A
- Cavalier ENA EN PLACE (ENA = 5 V en permanence). Vitesse et sens par PWM sur IN1 ou IN2 (l'autre à 0), 10 kHz. IN1 = IN2 = 0 : frein. DRIVEMOTOR_HORAIRE = PWM sur IN1, DRIVEMOTOR_ANTIHORAIRE = PWM sur IN2.
- Vérin sur OUT1 et OUT2. Alimentation 12 V : + sur la borne 12V, - sur la borne GND. Borne 5V vide, cavalier 5V-EN laissé en place. IN3, IN4, ENB inutilisés.
- P13 (schéma PCB-12 Rev B-02) : pins 1 à 4 reliées directement à PD13 / PD12 / PD15 / PD14, pin 5 = GND, pin 6 = 3,3 V.
- Le L298N perd environ 2 V : le vérin reçoit environ 10 V.
- Vérin : course 102 mm, 53 mm/s à vide, 26 mm/s en charge, arrêt interne en bout de course, aucun retour de position (position = vitesse x durée).

## Capteurs de niveau
ClickBoard TCA6416A, 3 capteurs inductifs : `INDUCTIVE_PIN_1` à `3` = 7, 6, 5 pour les niveaux 0 (bas) à 2, niveau actif 0 (inductive_sensor.h).

## Limites et raccordement final
- Heartbeat 0x041 : noeud.c de William envoie toujours « prêt » (1), même en mouvement ou arrêté. T11 / T12 l'acceptent, mais l'état réel (2 occupé, 3 arrêt verrouillé) demande un crochet dans son noeud.c : à lui demander.
- Les hauteurs, vitesses et durées correspondent aux calibrations du montage ; l'applicateur de livraison préserve les ajustements locaux.
- Référence avec les fins de course (ESA-09, TI-02) : pas de capteur de rotation branché.
- La livraison finale démarre explicitement le profil intégré `BorneMoteurs` de Sedrick. Il raccorde T04/T06/T11/T12/T13 avec `ordre_sortie="elevation_rotation"`. Les anciens points d'entrée génériques ne sont pas ceux du lanceur final.
- T11 et T12 utilisent désormais le détecteur IR du Haut (0x302 -> 0x311, transitions 0x310). Une resynchronisation 0x311 ne fabrique pas un passage ; l'IR invalide continue de verrouiller le Pi.
- Le profil intégré utilise un délai de mouvement de 90 s et un délai de référencement de 180 s. Ces délais ne remplacent pas une confirmation de fin CAN.
