/**
 * @file    can_borne.h
 * @brief   Service CAN du STM32 Borne (partageable avec T01 / T07).
 *
 * Un seul module initialise CAN1. Les trames reçues sont copiées en
 * interruption dans une file circulaire, puis lues dans la boucle principale.
 *
 * Projet ESA - 243-557 - Automne 2026
 * Adaptation et intégration : Sedrick Noiseux, 2026-12-02.
 * Base : service CAN d'Edwin Quito. Ajouts : files TX/RX, priorité aux arrêts,
 * validation des trames et diagnostics. Voir INTEGRATION_SEDRICK.md.
 */
#ifndef CAN_BORNE_H
#define CAN_BORNE_H

#include <stdbool.h>
#include <stdint.h>
#include "main.h"          /* CAN_HandleTypeDef */

/* Une trame CAN standard (identifiant 11 bits, 0 à 8 octets de données) */
typedef struct
{
    uint16_t id;
    uint8_t  dlc;
    uint8_t  data[8];
} TrameCan;

/* Configure le filtre, démarre CAN1 et active l'interruption de réception */
bool CanBorne_Init(CAN_HandleTypeDef *hcan);

/* Copie la trame dans la file TX. true = prise en charge, PAS un accusé du RPi.
 * Appeler CanBorne_Task régulièrement ; false = file pleine ou entrée invalide.
 * Appel depuis la boucle principale seulement (pas depuis une interruption). */
bool CanBorne_Envoyer(uint16_t id, const uint8_t *data, uint8_t dlc);
void CanBorne_Task(void);

typedef struct
{
    uint32_t rx_perdues;
    uint32_t rx_invalides;
    uint32_t tx_refusees;
    uint32_t tx_erreurs_hal;
} CanBorne_Stats;
CanBorne_Stats CanBorne_LireStats(void);
bool CanBorne_CommunicationBloquee(void);

/* Les arrêts passent avant la file normale et annulent les anciennes commandes.
 * Sinon retire la trame la plus ancienne ; false si la file est vide. */
bool CanBorne_Recevoir(TrameCan *trame);

#endif /* CAN_BORNE_H */
