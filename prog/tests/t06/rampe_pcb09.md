# T06 — Détecteur IR de la rampe (PCB-09), STM32 HAUT

William MacDonald, 4 déc. 2026. Code dans `prog/stm32_bas/Core/Src` : `t06_rampe.c` (détecteur), `t06_feu.c` (feu vert / rouge), `t06_pcb04.c` (sorties du port 0) et `essai_rampe.c` (console du HAUT). Tests sur PC : `test_t06_rampe.c` (55/55 dans les deux sens de détection), `test_t06_feu.c` (28/28), `test_t06_pcb04_sorties.c` (20/20).

**Essayé sur le banc le 4 déc. 2026** (voir « Résultat de l'essai » plus bas) : canal S0 et bit P0.3 confirmés, sens **faisceau** (`T06R_PRESENCE_SI_PORTEUSE 0`), feu vert / rouge correct. Pas encore essayé dans la maquette ni avec le `stm32_haut` de Javier.

## Ce que fait le code

- Toutes les 20 ms : lecture du récepteur émetteur éteint (s'il est actif, c'est un parasite), puis rafale de 38 kHz d'environ 2 ms et lecture de mesure, puis émetteur éteint.
- Présence ou absence confirmée après 4 mesures identiques : au plus environ 85 ms (exigence : 250 ms).
- 0x310 `[0, état, compteur]` à chaque changement confirmé. 0x311 `[état, compteur, validité]` au démarrage, toutes les 60 s, quand la validité change, et sur demande : 0x302 `[2]` ou `[FF]`, 0x080 `[1]` ou `[3]`. Une demande ne crée jamais de 0x310.
- Validité 0 après 4 cycles de suite avec parasite ou erreur I2C.
- Feu de la PCB-09 (pris en charge par William le 4 déc. 2026). Le protocole v1.6 n'a aucune trame pour lui : le HAUT l'allume seul, d'après le détecteur.
  - Vert fixe : rampe libre et détecteur fiable.
  - Rouge fixe : véhicule sur la rampe.
  - Rouge clignotant (1 Hz) : détecteur non fiable ou état inconnu (démarrage, parasite, erreur I2C).
  - Règle de l'énoncé : « Aucune nouvelle entrée n'est autorisée tant que cette zone n'est pas libérée. »

## Câblage

IR_PWM et IR_OUT reprennent l'ancien bloc barré du plan de câblage (confirmés sur le banc le 4 déc. 2026). GLED et RLED sont branchés par William le 4 déc. 2026 (dans le bloc barré, RLED était sur P0.5, maintenant le capteur d'étage 3 de Javier).

| PCB-04 du MikroBus 2 du HAUT | Signal | PCB-09 J1 |
|---|---|---|
| J1 broche 9 (V_3V3) | P3V3 | 1 |
| J2 broche 1 (S0 du TMUX1308) | IR_PWM | 2 |
| J1 broche 4 (P0.3) | IR_OUT | 3 |
| J1 broche 2 (P0.1, sortie) | GLED (vert) | 4 |
| J1 broche 3 (P0.2, sortie) | RLED (rouge) | 5 |
| J1 broche 10 (GND) | GND | 6 |

- P0.5 à P0.7 : capteurs inductifs d'étage (Javier). Encore libres : P0.0 et P0.4.
- Une DEL du feu s'allume quand sa broche est à 0 (anode au 3,3 V par 330 Ω sur la PCB-09, environ 4 mA).
- Bornier J1 de la PCB-09 : pas de numéro sur la carte. Le point blanc près de « J1 » marque normalement la borne 1. À confirmer au multimètre, hors tension : borne 3 et pastille carrée de U1 (OUT) en continuité, borne 6 et pastille du milieu (GND) en continuité, borne 1 et 3e pastille (VS) à environ 100 Ω (R3).
- La DEL IR reçoit environ 6 mA (R4 = 330 Ω sous 3,3 V) : la portée est courte. Placer la carte pour que la voiture passe à quelques centimètres.

## Essai sur le banc

Carte HAUT flashée avec `stm32_bas` : `esa_noeud.h` à HAUT, `ESSAI_RAMPE 1` dans `main.c`. La version d'essai cherche la PCB-04 sur le MikroBus 2, sinon sur le MikroBus 1 ; la commande `rampe` dit laquelle est utilisée. STM32 seule, sans autre nœud sur le bus : mettre aussi `ESSAI_CAN_LOOPBACK 1` (à remettre à 0 avant le commit).

1. **Démarrage.** La console ne doit pas afficher `ERREUR : aucune PCB-04`. Environ 0,1 s après, elle affiche `-> 0x311 IR_ENTREE_COMPLET : rampe absence, evenements 0, VALIDE`. Le feu clignote rouge un court instant, puis passe au vert.
2. **Feu.** `rampe feu vert`, `rampe feu rouge`, `rampe feu eteint` : vérifier que la bonne DEL s'allume, puis `rampe feu auto`.
3. **Câblage et sens.** Taper `rampe brut` sans rien devant la PCB-09, puis avec la voiture devant.
   - Faisceau (défaut, relevé au banc) : `#` sur P0.3, ligne « emetteur allume », seulement sans la voiture.
   - `#` seulement avec la voiture : réflexion. Taper `rampe sens reflexion`.
   - `#` sur un autre bit : taper `rampe bit N`.
   - Aucun `#` : mauvais canal. Essayer `rampe canal 1`, puis `2`, etc.
   - `#` sur la ligne « emetteur eteint » : parasite (autre source IR, ou récepteur mal branché).
4. **Démonstration de la grille.** Avec la voiture sur la rampe, la console affiche `-> 0x310 ... PRESENCE (evenement 1)` et le feu passe au rouge. Quand on la retire : `absence (evenement 2)` et feu vert. Sur la console du BAS : `<- 0x310 IR_ENTREE_CHANGEMENT ...`.
5. **Demandes.** Depuis la console du BAS : `ir lire haut` (réponse 0x311), `ir lire tous` (0x301 et 0x311). Depuis le HAUT seul : `rampe lire`.
6. **Valeurs trouvées.** Les reporter dans `t06_rampe.h` (`T06R_CANAL_EMETTEUR`, `T06R_BIT_RECEPTEUR`, `T06R_PRESENCE_SI_PORTEUSE`), puis reflasher.

## Résultat de l'essai (4 déc. 2026)

STM32 seule flashée en HAUT, CAN en boucle interne, PCB-04 sur le MikroBus 1 (trouvée automatiquement), PCB-09 câblée comme ci-dessus.

- `rampe` : VALIDE, 0 erreur I2C, 0 parasite, 0 trame non envoyée sur environ 7 400 cycles (environ 2,5 min).
- `rampe feu vert` / `rampe feu rouge` : la bonne DEL s'allume.
- `rampe brut` : P0.3 sans `#` émetteur éteint (aucun parasite), `#` émetteur allumé quand la rampe est libre. La porteuse est donc reçue sans véhicule : sens faisceau. Avec le défaut de l'époque (réflexion), l'état et le feu étaient inversés (rouge quand la place était libre).
- Six changements présence / absence de suite, chacun avec son 0x310 (événements 1 à 6), et 0x311 périodique correct.
- Correction : `T06R_PRESENCE_SI_PORTEUSE` passé à 0 dans `t06_rampe.h`. Sans reflasher : `rampe sens faisceau`.

## Intégration dans `prog/stm32_haut` (Javier)

Copier depuis `prog/stm32_bas` :

- `Core/Inc` : `t06_ir.h`, `t06_pcb04.h`, `t06_rampe.h`, `t06_feu.h`
- `Core/Src` : `t06_pcb04.c`, `t06_rampe.c`, `t06_feu.c`, `noeud.c` (remplace l'ancien, qui appelle maintenant `T06R_TraiterTrame` sur le HAUT)

Ne pas copier `essai_rampe.*`, qui a besoin de la console.

Dans `main.c`, seulement dans les zones USER CODE :

```c
/* USER CODE BEGIN Includes */
#include "t06_pcb04.h"
#include "t06_rampe.h"
#include "t06_feu.h"

/* USER CODE BEGIN PV */
static T06_Pcb04 s_rampe_pcb04;                 /* ClickBoard du MikroBus 2 (rampe) */
static T06_Carte s_rampe_carte;

/* USER CODE BEGIN 2 : AVANT ParkingHigh_Init(&hi2c1) */
(void)T06_Pcb04_Init(&s_rampe_pcb04, &hi2c1, &htim2, TIM_CHANNEL_2);
s_rampe_carte = T06_Pcb04_Interface(&s_rampe_pcb04);
(void)T06_Pcb04_DefinirSorties(&s_rampe_pcb04, T06F_MASQUE_SORTIES, T06F_NIVEAUX_ETEINTS); /* feu : P0.1, P0.2 */
/* ... ParkingHigh_Init, CanEsa_Init, T07_Init, Noeud_Init ... puis : */
(void)T06R_Init(&s_rampe_carte, CanEsa_Envoyer, HAL_GetTick());
(void)T06F_Init(T06_Pcb04_EcrireSorties, &s_rampe_pcb04, HAL_GetTick());

/* USER CODE BEGIN 3, dans while(1), après T07_Tache(now) */
T06R_Tache(now);
T06F_Tache(now);
```

Ce montage a été compilé avec les en-têtes actuels de `stm32_haut` (`-DESA_NOEUD=ESA_NOEUD_HAUT`, aucun avertissement), mais pas lié ni essayé sur sa carte.

- **Ordre.** `T06_Pcb04_Init` passe avant `ParkingHigh_Init` : elle débloque l'I2C1 si un reset a eu lieu au milieu d'une lecture, ce qui aide aussi ses capteurs d'étage.
- **CubeMX.** Rien à changer : son TIM2 CH2 sur PA1 est déjà à 38 kHz (période 2210, impulsion 1105).
- **Temps de boucle.** Une seule opération I2C par appel de `T06R_Tache`, environ 0,4 ms. En panne I2C seulement, ça peut bloquer plus longtemps : jusqu'à 3 accès qui attendent le délai du pilote (25 à 100 ms chacun), puis une reprise de 5 à 50 ms, au plus une fois par seconde. Dans ce cas, ses lectures de capteurs d'étage échouent aussi.
- **Port 0 partagé.** P0.1 et P0.2 sont en sorties (feu) ; `t06_pcb04` les remet en sorties, au dernier niveau voulu, après chaque reprise de la carte. Ses capteurs d'étage (P0.5 à P0.7) restent des entrées.

## Points pour l'équipe

- Feu de la rampe : William s'en occupe ; le HAUT le décide seul d'après l'IR, car le protocole v1.6 n'a aucune trame pour lui. Si le RPi doit un jour le commander, il faudra ajouter une trame au protocole.
- Plan de câblage : le bloc PCB-09 du HAUT est barré et RLED y est sur P0.5, maintenant pris par un capteur d'étage. Il est à refaire avec le câblage ci-dessus.
- RPi (T12 `retrait.py`) : les compteurs reçus ne sont jamais remis à zéro. Après un reset d'un STM32, son compteur repart à 0 et les trames sont ignorées comme « anciennes » (écart > 127) jusqu'à ce qu'il rattrape l'ancien. Ça touche aussi le BAS (0x300 / 0x301).
