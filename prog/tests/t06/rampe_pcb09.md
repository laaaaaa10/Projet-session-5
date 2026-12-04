# T06 — Détecteur IR de la rampe (PCB-09), STM32 HAUT

William MacDonald, 4 déc. 2026. Code : `prog/stm32_bas/Core/Src/t06_rampe.c` (logique) et `essai_rampe.c` (console du HAUT). Tests sur PC : `test_t06_rampe.c` (55/55 dans les deux sens de détection).

**Pas encore essayé sur le matériel.** Le canal, le bit et le sens de détection ci-dessous sont des valeurs par défaut à confirmer sur le banc.

## Ce que fait le code

- Toutes les 20 ms : lecture du récepteur émetteur éteint (s'il est actif, c'est un parasite), puis rafale de 38 kHz d'environ 2 ms et lecture de mesure, puis émetteur éteint.
- Présence ou absence confirmée après 4 mesures identiques : au plus environ 85 ms (exigence : 250 ms).
- 0x310 `[0, état, compteur]` à chaque changement confirmé. 0x311 `[état, compteur, validité]` au démarrage, toutes les 60 s, quand la validité change, et sur demande : 0x302 `[2]` ou `[FF]`, 0x080 `[1]` ou `[3]`. Une demande ne crée jamais de 0x310.
- Validité 0 après 4 cycles de suite avec parasite ou erreur I2C.
- Le feu vert/rouge de la PCB-09 (GLED, RLED) n'est pas géré : le protocole v1.6 n'a aucune trame pour lui et personne ne l'a en charge.

## Câblage supposé

Il reprend l'ancien bloc barré du plan de câblage, sauf RLED : P0.5 est maintenant le capteur d'étage 3 de Javier.

| PCB-04 du MikroBus 2 du HAUT | Signal | PCB-09 J1 |
|---|---|---|
| J1 broche 9 (V_3V3) | P3V3 | 1 |
| J2 broche 1 (S0 du TMUX1308) | IR_PWM | 2 |
| J1 broche 4 (P0.3) | IR_OUT | 3 |
| — | GLED | 4 (non branché par T06) |
| — | RLED | 5 (non branché par T06) |
| J1 broche 10 (GND) | GND | 6 |

- P0.5 à P0.7 : capteurs inductifs d'étage (Javier). Libres pour le feu : P0.0 à P0.2 et P0.4.
- La DEL IR reçoit environ 6 mA (R4 = 330 Ω sous 3,3 V) : la portée est courte. Placer la carte pour que la voiture passe à quelques centimètres.

## Essai sur le banc

Carte HAUT flashée avec `stm32_bas` : `esa_noeud.h` à HAUT, `ESSAI_RAMPE 1` dans `main.c`. Il faut une PCB-04 sur le MikroBus 2. Sinon, mettre `ESSAI_RAMPE 0`.

1. **Démarrage.** La console ne doit pas afficher `ERREUR : PCB-04 du MikroBus 2`. Environ 0,1 s après, elle affiche `-> 0x311 IR_ENTREE_COMPLET : rampe absence, evenements 0, VALIDE`.
2. **Câblage et sens.** Taper `rampe brut` sans rien devant la PCB-09, puis avec la voiture devant.
   - Réflexion (défaut) : `#` sur P0.3, ligne « emetteur allume », seulement avec la voiture.
   - `#` seulement sans la voiture : faisceau. Taper `rampe sens faisceau`.
   - `#` sur un autre bit : taper `rampe bit N`.
   - Aucun `#` : mauvais canal. Essayer `rampe canal 1`, puis `2`, etc.
   - `#` sur la ligne « emetteur eteint » : parasite (autre source IR, ou récepteur mal branché).
3. **Démonstration de la grille.** Avec la voiture sur la rampe, la console affiche `-> 0x310 ... PRESENCE (evenement 1)`. Quand on la retire : `absence (evenement 2)`. Sur la console du BAS : `<- 0x310 IR_ENTREE_CHANGEMENT ...`.
4. **Demandes.** Depuis la console du BAS : `ir lire haut` (réponse 0x311), `ir lire tous` (0x301 et 0x311). Depuis le HAUT seul : `rampe lire`.
5. **Valeurs trouvées.** Les reporter dans `t06_rampe.h` (`T06R_CANAL_EMETTEUR`, `T06R_BIT_RECEPTEUR`, `T06R_PRESENCE_SI_PORTEUSE`), puis reflasher.

## Intégration dans `prog/stm32_haut` (Javier)

Copier depuis `prog/stm32_bas` :

- `Core/Inc` : `t06_ir.h`, `t06_pcb04.h`, `t06_rampe.h`
- `Core/Src` : `t06_pcb04.c`, `t06_rampe.c`, `noeud.c` (remplace l'ancien, qui appelle maintenant `T06R_TraiterTrame` sur le HAUT)

Ne pas copier `essai_rampe.*`, qui a besoin de la console.

Dans `main.c`, seulement dans les zones USER CODE :

```c
/* USER CODE BEGIN Includes */
#include "t06_pcb04.h"
#include "t06_rampe.h"

/* USER CODE BEGIN PV */
static T06_Pcb04 s_rampe_pcb04;                 /* ClickBoard du MikroBus 2 (rampe) */
static T06_Carte s_rampe_carte;

/* USER CODE BEGIN 2 : AVANT ParkingHigh_Init(&hi2c1) */
(void)T06_Pcb04_Init(&s_rampe_pcb04, &hi2c1, &htim2, TIM_CHANNEL_2);
s_rampe_carte = T06_Pcb04_Interface(&s_rampe_pcb04);
/* ... ParkingHigh_Init, CanEsa_Init, T07_Init, Noeud_Init ... puis : */
(void)T06R_Init(&s_rampe_carte, CanEsa_Envoyer, HAL_GetTick());

/* USER CODE BEGIN 3, dans while(1), après T07_Tache(now) */
T06R_Tache(now);
```

Ce montage a été compilé avec les en-têtes actuels de `stm32_haut` (`-DESA_NOEUD=ESA_NOEUD_HAUT`, aucun avertissement), mais pas lié ni essayé sur sa carte.

- **Ordre.** `T06_Pcb04_Init` passe avant `ParkingHigh_Init` : elle débloque l'I2C1 si un reset a eu lieu au milieu d'une lecture, ce qui aide aussi ses capteurs d'étage.
- **CubeMX.** Rien à changer : son TIM2 CH2 sur PA1 est déjà à 38 kHz (période 2210, impulsion 1105).
- **Temps de boucle.** Une seule opération I2C par appel de `T06R_Tache`, environ 0,4 ms. En panne I2C seulement, ça peut bloquer plus longtemps : jusqu'à 3 accès qui attendent le délai du pilote (25 à 100 ms chacun), puis une reprise de 5 à 50 ms, au plus une fois par seconde. Dans ce cas, ses lectures de capteurs d'étage échouent aussi.
- **Feu sur le port 0.** Si quelqu'un met plus tard GLED ou RLED en sortie sur le port 0, la réinitialisation de `t06_pcb04` remet le port 0 en entrées : il faudra l'adapter.

## Points pour l'équipe

- Feu vert/rouge de la rampe : aucune trame CAN, aucun responsable.
- Plan de câblage : le bloc PCB-09 du HAUT est barré et RLED y est sur P0.5, maintenant pris par un capteur d'étage. Il est à refaire.
- RPi (T12 `retrait.py`) : les compteurs reçus ne sont jamais remis à zéro. Après un reset d'un STM32, son compteur repart à 0 et les trames sont ignorées comme « anciennes » (écart > 127) jusqu'à ce qu'il rattrape l'ancien. Ça touche aussi le BAS (0x300 / 0x301).
