/*
 * parking_high.h
 *
 *  Created on: 25 nov. 2026
 *      Author: Javier Bolduc
 *
 * Stationnement haut : ascenseur (T08, niveaux 0 à 2), plateau tournant (T09, positions 0 à 7), bras (T10).
 * Commandes non bloquantes, les mêmes que celles que T11 / T12 enverront par CAN. Voir le README.
 */

#ifndef INC_PARKING_HIGH_H_
#define INC_PARKING_HIGH_H_

#include "stm32f4xx_hal.h"

/* Niveau 0 = entrée. Niveau 1 = sortie + places 1 à 7. Niveau 2 = places 8 à 14. Position 0 = entrée / sortie. */
#define PARKING_LEVEL_COUNT         3U
#define PARKING_PLACES_PER_LEVEL    7U
#define PARKING_PLACE_COUNT         ((PARKING_LEVEL_COUNT - 1U) * PARKING_PLACES_PER_LEVEL)

/* Résultat de la dernière commande (DB1 des réponses CAN de l'équipe) */
#define RES_REFUSEE                 0U      /* réponse CAN seulement */
#define RES_ACCEPTEE                1U      /* en cours */
#define RES_TERMINEE                2U
#define RES_INTERROMPUE             3U      /* ParkingHigh_Stop */
#define RES_DEFAUT                  4U      /* capteur jamais atteint ou illisible, moteur refusé */

/* Codes de refus (DB3 des réponses CAN) */
#define CODE_BRAS_NON_RETRACTE      0x01U
#define CODE_OCCUPE                 0x02U
#define CODE_INVALIDE               0x03U
#define CODE_NON_REFERENCE          0x04U   /* Home d'abord (démarrage, arrêt ou défaut) */
#define CODE_PLATEAU_PERDU          0x05U   /* arrêt pendant une rotation : plateau à la main sur la position 0, puis reset */

/* État du bras (DB2 de BRAS_ETAT) */
#define BRAS_INCONNU                0U
#define BRAS_RETRACTE               1U
#define BRAS_DEPLOYE                2U
#define BRAS_MOUVEMENT              3U

#define POSITION_INCONNUE           0xFFU

/* Bras DC, ClickBoard (I2C) et capteurs de niveau. Une fois, après les MX_..._Init. */
HAL_StatusTypeDef ParkingHigh_Init(I2C_HandleTypeDef *hi2c);

/* Dans while(1), à chaque tour : fait avancer le mouvement en cours. */
void ParkingHigh_Process(void);

/* Commandes non bloquantes : 0 = acceptée, sinon un code de refus. Une seule à la fois. */
uint8_t ParkingHigh_Home(void);                       /* rétracte le bras, position 0, niveau 0 ; réarme après Stop */
uint8_t ParkingHigh_GoToLevel(uint8_t level);         /* ÉLÉVATION DEPLACER, niveau 0 à 2 (bras rétracté) */
uint8_t ParkingHigh_Lift(void);                       /* ÉLÉVATION SOULEVER */
uint8_t ParkingHigh_Lower(void);                      /* ÉLÉVATION ABAISSER */
uint8_t ParkingHigh_GoToPosition(uint8_t position);   /* ROTATION DEPLACER, position 0 à 7 (bras rétracté) */
uint8_t ParkingHigh_Extend(void);                     /* BRAS DEPLOYER */
uint8_t ParkingHigh_Retract(void);                    /* BRAS RETRACTER */

/* Arrêt immédiat, appelable en interruption : moteurs coupés, tout est refusé jusqu'à Home. */
void    ParkingHigh_Stop(void);

uint8_t ParkingHigh_Result(void);                     /* RES_ACCEPTEE, RES_TERMINEE, RES_INTERROMPUE ou RES_DEFAUT */
uint8_t ParkingHigh_IsBusy(void);
void    ParkingHigh_Read(uint8_t *level, uint8_t *position, uint8_t *arm, uint8_t *is_referenced);

/* Tests au banc sans CAN : enchaînent les commandes ci-dessus (même retour que les commandes). */
uint8_t ParkingHigh_PrepareStore(void);               /* Home, puis déploie le bras à l'entrée */
uint8_t ParkingHigh_Store(uint8_t place);             /* voiture sur le bras -> place 1 à 14, puis retour */
uint8_t ParkingHigh_Retrieve(uint8_t place);          /* place 1 à 14 -> sortie (niveau 1, position 0), puis retour */

#endif /* INC_PARKING_HIGH_H_ */
