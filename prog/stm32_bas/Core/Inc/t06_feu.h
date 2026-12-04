/*
 * t06_feu.h
 *
 *  Created on: 4 déc. 2026
 *      Author: William MacDonald (T06)
 *
 * Feu de la rampe (PCB-09 : DEL verte D2 = GLED, DEL rouge D3 = RLED), STM32 HAUT.
 *
 * Le protocole CAN v1.6 n'a aucune trame pour ce feu. Décision de William (4 déc. 2026) :
 * le HAUT l'allume seul, d'après le détecteur IR de la rampe (t06_rampe) :
 *   vert fixe        = rampe libre (absence confirmée) et détecteur fiable
 *   rouge fixe       = véhicule sur la rampe (présence confirmée) et détecteur fiable
 *   rouge clignotant = détecteur non fiable ou état inconnu (démarrage, parasite,
 *                      erreur I2C), 1 Hz
 * (Énoncé : « Aucune nouvelle entrée n'est autorisée tant que cette zone n'est pas libérée. »)
 *
 * Câblage, sur la même PCB-04 que le détecteur (MikroBus 2 du HAUT) :
 *   GLED (PCB-09 J1 borne 4) → P0.1 du TCA6416A (PCB-04 J1 broche 2)
 *   RLED (PCB-09 J1 borne 5) → P0.2 du TCA6416A (PCB-04 J1 broche 3)
 * Une DEL s'allume quand sa broche est à 0 (anode au 3,3 V par 330 Ω sur la PCB-09).
 *
 * Ce module ne touche pas au matériel : il écrit le port 0 par une fonction fournie
 * (T06_Pcb04_EcrireSorties ; les tests sur PC la simulent). Il n'écrit que lorsque
 * l'affichage change ; après un échec, il réessaie au plus toutes les 100 ms.
 */

#ifndef INC_T06_FEU_H_
#define INC_T06_FEU_H_

#include <stdbool.h>
#include <stdint.h>

#define T06F_BIT_VERT                    1u      /* P0.1 */
#define T06F_BIT_ROUGE                   2u      /* P0.2 */
#define T06F_MASQUE_SORTIES              ((uint8_t)((1u << T06F_BIT_VERT) | (1u << T06F_BIT_ROUGE)))
#define T06F_NIVEAUX_ETEINTS             0xFFu   /* toutes les DEL éteintes (actif bas) */
#define T06F_DEMI_PERIODE_CLIGNOTEMENT_MS 500u   /* 1 Hz */
#define T06F_DELAI_NOUVEL_ESSAI_MS       100u

/* Écrit le port 0 du TCA6416A (bits du feu à 0 = DEL allumée). */
typedef bool (*T06F_EcrirePort)(void *ctx, uint8_t niveaux_p0);

typedef enum
{
    T06F_AUTO = 0,          /* selon le détecteur IR (fonctionnement normal) */
    T06F_FORCE_ETEINT,      /* essais au banc seulement */
    T06F_FORCE_VERT,
    T06F_FORCE_ROUGE
} T06F_Mode;

typedef enum
{
    T06F_ETEINT = 0,
    T06F_VERT,
    T06F_ROUGE,
    T06F_ROUGE_CLIGNOTANT
} T06F_Affichage;

/* À appeler après T06R_Init. N'écrit rien : la première écriture se fait dans T06F_Tache. */
bool T06F_Init(T06F_EcrirePort ecrire, void *ctx, uint32_t maintenant_ms);

/* À appeler dans la boucle principale, après T06R_Tache. */
void T06F_Tache(uint32_t maintenant_ms);

void           T06F_Forcer(T06F_Mode mode);      /* console : vérifier le câblage du feu */
T06F_Mode      T06F_LireMode(void);
T06F_Affichage T06F_LireAffichage(void);
uint32_t       T06F_ErreursEcriture(void);

#endif /* INC_T06_FEU_H_ */
