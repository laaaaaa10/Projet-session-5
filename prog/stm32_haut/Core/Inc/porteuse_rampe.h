/* Integration rampe : Sedrick Noiseux, 2026-12-08.
 * MB1 conserve PB1, mais utilise TIM1_CH3N (AF1), independant de TIM3/moteur.
 * Les pilotes T06 de William restent inchanges. */
#ifndef PORTEUSE_RAMPE_H
#define PORTEUSE_RAMPE_H

#include "stm32f4xx_hal.h"
#include <stdbool.h>

#define PORTEUSE_RAMPE_CANAL TIM_CHANNEL_3

bool PorteuseRampe_Init(void);
TIM_HandleTypeDef *PorteuseRampe_Timer(void);
/* A appeler apres T06_Pcb04_Init : active la sortie complementaire PB1. */
bool PorteuseRampe_Demarrer(void);

#endif
