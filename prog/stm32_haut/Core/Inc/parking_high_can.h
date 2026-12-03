/*
 * parking_high_can.h
 *
 *  Created on: 3 déc. 2026
 *      Author: Javier Bolduc
 *
 */

#ifndef INC_PARKING_HIGH_CAN_H_
#define INC_PARKING_HIGH_CAN_H_

#include "esa_can.h"

void ParkingHighCan_Init(void);                         /* après Noeud_Init (William) */
void ParkingHighCan_Frame(const TrameCan *frame);       /* chaque trame reçue (observateur de noeud.c) */
void ParkingHighCan_Task(void);                         /* chaque tour de boucle, après ParkingHigh_Process */

#endif /* INC_PARKING_HIGH_CAN_H_ */
