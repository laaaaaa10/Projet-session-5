/*
 * t06_rampe.h
 *
 *  Created on: 4 déc. 2026
 *      Author: William MacDonald (T06)
 *
 * T06 — Détecteur IR commun de la rampe (entrée et sortie), STM32 HAUT
 * (Protocole CAN v1.6, section 6 ; document maître : « STM32 Haut — rampe »).
 *
 * Montage confirme par Sedrick le 8 dec. 2026 : PCB-09 (Rampe) reliee a la
 * ClickBoard PCB-04 du MikroBus 1 du HAUT (I2C3 PA8/PC9, porteuse PB1).
 * Integration : TIM1 CH3N / AF1 sur PB1, independant du TIM3 de l'elevation.
 * Les capteurs inductifs d'etage restent sur la PCB-04 du MikroBus 2 / I2C1.
 * Bornier J1 de la PCB-09 :
 *   1 P3V3   ← V_3V3 de la PCB-04
 *   2 IR_PWM ← sortie S<T06R_CANAL_EMETTEUR> du TMUX1308 (connecteur J2 de la PCB-04) :
 *              porteuse 38 kHz vers la DEL IR D1 (IR928-6C-F) par le transistor Q1
 *   3 IR_OUT → P0.<T06R_BIT_RECEPTEUR> du TCA6416A (connecteur J1 de la PCB-04) :
 *              sortie du TSSP4038 (U1), basse = porteuse reçue
 *   4 GLED → P0.1, 5 RLED → P0.2 : feu vert / rouge, géré par t06_feu (selon cet état)
 *   6 GND
 * Relevé sur le banc le 4 déc. 2026 (STM32 seule, PCB-04 sur le MikroBus 1) : canal S0
 * et bit P0.3 confirmés ; sens FAISCEAU : sans véhicule, le récepteur reçoit la porteuse
 * de la DEL IR et un véhicule la coupe (T06R_PRESENCE_SI_PORTEUSE = 0), comme pour les
 * places du BAS. Commandes de banc : « rampe brut », « rampe canal », « rampe bit »,
 * « rampe sens » d'essai_rampe.
 *
 * Ce module ne touche pas au matériel : il passe par l'interface T06_Carte de t06_ir.h
 * (t06_pcb04.c la fournit ; les tests sur PC la simulent).
 *
 * Cycle (non bloquant, une seule opération I2C par appel de T06R_Tache) :
 *   1. émetteur éteint depuis la fin du cycle précédent : lecture « ambiante » ;
 *      récepteur actif à ce moment = parasite (autre source IR, récepteur bloqué) ;
 *   2. émetteur allumé ; après T06R_DELAI_STABILISATION_MS, lecture de mesure ;
 *   3. émetteur éteint : le TSSP4038 reçoit des rafales, jamais une porteuse continue.
 * Un changement est confirmé après T06R_LECTURES_CONFIRMATION mesures identiques
 * (au plus ~85 ms avec les valeurs ci-dessous ; exigence : 250 ms).
 * Validité : perdue après T06R_CYCLES_VALIDITE cycles mauvais de suite (parasite ou
 * erreur I2C), retrouvée après autant de bons cycles avec un état confirmé.
 *
 * Trames CAN :
 *   0x310 IR_ENTREE_CHANGEMENT [0, état, compteur] à chaque changement confirmé ;
 *         la première confirmation (démarrage) n'en envoie pas
 *   0x311 IR_ENTREE_COMPLET    [état, compteur, validité] au démarrage après validation
 *         (au plus tard après T06R_DELAI_MAX_VALIDATION_MS, alors avec validité 0),
 *         toutes les 60 s, sur demande et quand la validité change
 *   0x302 IR_LECTURE_CMD [cible] reçue : 2 (HAUT) ou 0xFF (tous) → 0x311
 *   0x080 SYNCHRO_CMD [action] reçue : 0x01 (capteurs) ou 0x03 (tous) → 0x311
 * Une resynchronisation (0x311) ne crée jamais de 0x310 et ne change pas le compteur.
 * États CAN : 0 = absence, 1 = présence physique (et non le niveau électrique).
 * Le compteur est indépendant de celui du BAS (0x300 / 0x301).
 */

#ifndef INC_T06_RAMPE_H_
#define INC_T06_RAMPE_H_

#include <stdbool.h>
#include <stdint.h>
#include "t06_ir.h"     /* T06_Carte, T06_EnvoyerTrame, T06_Etat */

/* ---- Câblage (confirmé sur le banc le 4 déc. 2026 ; voir le plan de câblage) ---- */
#ifndef T06R_CANAL_EMETTEUR
#define T06R_CANAL_EMETTEUR          0u      /* S0 du TMUX1308 (PCB-04 J2 broche 1) → PCB-09 J1 broche 2 */
#endif
#ifndef T06R_BIT_RECEPTEUR
#define T06R_BIT_RECEPTEUR           3u      /* P0.3 du TCA6416A (PCB-04 J1 broche 4) ← PCB-09 J1 broche 3 */
#endif
/* 1 = véhicule présent quand la porteuse est reçue (réflexion sur le véhicule) ;
 * 0 = véhicule présent quand la porteuse n'est plus reçue (faisceau coupé) : relevé au banc. */
#ifndef T06R_PRESENCE_SI_PORTEUSE
#define T06R_PRESENCE_SI_PORTEUSE    0
#endif

/* ---- Paramètres ---- */
#define T06R_PERIODE_CYCLE_MS          20u     /* une lecture ambiante + une mesure */
#define T06R_DELAI_STABILISATION_MS    2u      /* émetteur allumé → mesure (comme au BAS) */
#define T06R_LECTURES_CONFIRMATION     4u      /* mesures identiques pour confirmer un état */
#define T06R_CYCLES_VALIDITE           4u      /* cycles de suite pour perdre / retrouver la validité */
#define T06R_PERIODE_COMPLET_MS        60000u  /* 0x311 périodique */
#define T06R_DELAI_MAX_VALIDATION_MS   1000u   /* 1er 0x311 au plus tard après ce délai */

typedef struct
{
    uint32_t cycles;               /* cycles complets */
    uint32_t erreurs_carte;        /* échecs de choisir_emetteur ou lire_recepteurs */
    uint32_t parasites;            /* débuts de parasite (récepteur actif sans émetteur) */
    uint32_t changements;          /* 0x310 envoyés */
    uint32_t complets;             /* 0x311 envoyés */
    uint32_t trames_non_envoyees;
} T06R_Stats;

/* carte : PCB-04 du MikroBus 1 (T06_Pcb04_Interface). Éteint l'émetteur. */
bool T06R_Init(const T06_Carte *carte, T06_EnvoyerTrame envoyer, uint32_t maintenant_ms);

/* À appeler dans la boucle principale (non bloquant : au plus un court accès I2C). */
void T06R_Tache(uint32_t maintenant_ms);

/* Trame CAN reçue (seules 0x302 et 0x080 sont traitées). */
void T06R_TraiterTrame(uint16_t id, uint8_t dlc, const uint8_t *data);

/* ---- Banc : changer le câblage ou le sens sans reflasher ----
 * Redémarre la détection (état inconnu, nouveau 0x311 après validation) ; le compteur
 * d'événements continue. Reporter ensuite les bonnes valeurs dans les #define ci-dessus. */
bool T06R_ChoisirCablage(uint8_t canal, uint8_t bit, bool presence_si_porteuse, uint32_t maintenant_ms);
void T06R_LireCablage(uint8_t *canal, uint8_t *bit, bool *presence_si_porteuse);

/* ---- Lecture de l'état (console, diagnostic) ---- */
T06_Etat   T06R_LireEtat(void);
bool       T06R_EstValide(void);
bool       T06R_Parasite(void);                          /* dernière lecture ambiante */
void       T06R_LireBruts(uint8_t *ambiant, uint8_t *mesure); /* port 0 : émetteur éteint / allumé */
uint8_t    T06R_Compteur(void);
T06R_Stats T06R_LireStats(void);

#endif /* INC_T06_RAMPE_H_ */
