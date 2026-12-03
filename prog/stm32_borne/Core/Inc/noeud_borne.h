/**
 * Adaptation et intégration : Sedrick Noiseux, 2026-12-02.
 * Supervision et raccordement du firmware Borne d'Edwin au T07 de William.
 * Voir INTEGRATION_SEDRICK.md (protocole, auteurs, limites des essais).
 */
#ifndef NOEUD_BORNE_H
#define NOEUD_BORNE_H
#include "can_borne.h"

void NoeudBorne_Init(SPI_HandleTypeDef *hspi);
void NoeudBorne_Task(void);
void NoeudBorne_TraiterTrame(const TrameCan *trame);
bool NoeudBorne_Verrouille(void);
bool NoeudBorne_RpiEnLigne(void);
uint8_t NoeudBorne_Etat(void);
#endif
