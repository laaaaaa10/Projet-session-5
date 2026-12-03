/*
 * parking_high_can.c
 *
 *  Created on: 3 déc. 2026
 *      Author: Javier Bolduc
 *
 */

#include "parking_high_can.h"
#include "parking_high.h"
#include "esa_can_ids.h"
#include "noeud.h"

#define TX_QUEUE_SIZE   8U

static TrameCan tx_queue[TX_QUEUE_SIZE];
static uint8_t  tx_head;
static uint8_t  tx_count;
static uint8_t  active;                                 /* commande acceptée : réponse finale à envoyer */
static uint16_t active_id;                              /* 0x200, 0x210 ou 0x220 */
static uint8_t  active_seq;
static uint8_t  rpi_before;
static uint8_t  stop_seen;                              /* arrêt reçu, pas encore traité par ParkingHigh_Process */

static void send(uint16_t id, const uint8_t *data, uint8_t dlc)
{
    if ((tx_count == 0U) && CanEsa_Envoyer(id, data, dlc))
    {
        return;
    }
    if (tx_count < TX_QUEUE_SIZE)                       /* boîtes d'émission pleines : envoyé au prochain tour, dans l'ordre */
    {
        TrameCan *slot = &tx_queue[(tx_head + tx_count) % TX_QUEUE_SIZE];
        slot->id = id;
        slot->dlc = dlc;
        for (uint8_t i = 0U; i < dlc; i++)
        {
            slot->data[i] = data[i];
        }
        tx_count++;
    }
}

/* [séquence, résultat, valeur, code] ; élévation : + référence (2 = référencée, 0 = non) */
static void reply(uint16_t id, uint8_t seq, uint8_t result, uint8_t code)
{
    uint8_t level, position, arm, referenced;
    uint8_t data[5];

    ParkingHigh_Read(&level, &position, &arm, &referenced);
    data[0] = seq;
    data[1] = result;
    data[2] = (id == CAN_ID_ELEVATION_ETAT) ? level : ((id == CAN_ID_ROTATION_ETAT) ? position : arm);
    data[3] = code;
    data[4] = (referenced != 0U) ? 2U : 0U;
    send(id, data, (id == CAN_ID_ELEVATION_ETAT) ? 5U : 4U);
}

static void report_end(void)
{
    if ((active != 0U) && (ParkingHigh_IsBusy() == 0U))
    {
        active = 0U;
        reply(active_id, active_seq, ParkingHigh_Result(), 0U);   /* RES_TERMINEE, RES_INTERROMPUE ou RES_DEFAUT */
    }
}

static uint8_t start(uint16_t id, uint8_t action, uint8_t param)
{
    if (id == CAN_ID_ELEVATION_CMD)
    {
        if (action == 1U)
        {
            return ParkingHigh_GoToLevel(param);
        }
        if (action == 3U)
        {
            return ParkingHigh_Lift();
        }
        if (action == 4U)
        {
            return ParkingHigh_Lower();
        }
    }
    else if (id == CAN_ID_ROTATION_CMD)
    {
        if (action == 1U)
        {
            return ParkingHigh_GoToPosition(param);
        }
    }
    else
    {
        if (action == 1U)
        {
            return ParkingHigh_Extend();
        }
        if (action == 2U)
        {
            return ParkingHigh_Retract();
        }
    }
    return CODE_INVALIDE;
}

/* ÉLÉVATION 0x100 / ROTATION 0x110 / BRAS 0x120 : [séquence, action, paramètre] */
static void command(const TrameCan *frame)
{
    uint16_t state_id = (uint16_t)(frame->id + 0x100U);
    uint8_t  read_action = (frame->id == CAN_ID_BRAS_CMD) ? 3U : 2U;
    uint8_t  code;

    if (frame->dlc < 3U)
    {
        if (frame->dlc != 0U)
        {
            reply(state_id, frame->data[0], RES_REFUSEE, CODE_INVALIDE);
        }
        return;
    }
    report_end();

    if (frame->data[1] == 0U)                           /* arrêt : tout s'arrête, réarmement obligatoire */
    {
        ParkingHigh_Stop();
        stop_seen = 1U;
        reply(state_id, frame->data[0], RES_TERMINEE, 0U);
        return;
    }
    if (frame->data[1] == read_action)
    {
        reply(state_id, frame->data[0], RES_TERMINEE, 0U);
        return;
    }
    code = start(frame->id, frame->data[1], frame->data[2]);
    if (code != 0U)
    {
        reply(state_id, frame->data[0], RES_REFUSEE, code);
        return;
    }
    active = 1U;
    active_id = state_id;
    active_seq = frame->data[0];
    reply(state_id, frame->data[0], RES_ACCEPTEE, 0U);
}

/* RÉARMEMENT 0x050 [séquence, 1] -> 0x051 [séquence, 1 accepté / 0 refusé, motif] ; non référencé : Home (les moteurs bougent) */
static void rearm(const TrameCan *frame)
{
    uint8_t level, position, arm, referenced;
    uint8_t reason = 0U;
    uint8_t data[3];

    if (frame->dlc == 0U)
    {
        return;
    }
    ParkingHigh_Read(&level, &position, &arm, &referenced);
    if ((frame->dlc != 2U) || (frame->data[1] != 1U))
    {
        reason = 1U;                                    /* format */
    }
    else if (!Noeud_RpiEnLigne())
    {
        reason = 2U;                                    /* heartbeat du RPi absent */
    }
    else if ((ParkingHigh_IsBusy() != 0U) || (stop_seen != 0U))
    {
        reason = 3U;                                    /* mouvement ou arrêt en cours */
    }
    else if ((referenced == 0U) && (ParkingHigh_Home() != 0U))
    {
        reason = 4U;                                    /* plateau perdu : le remettre à la main sur la position 0, puis reset */
    }
    data[0] = frame->data[0];
    data[1] = (reason == 0U) ? 1U : 0U;
    data[2] = reason;
    send(CAN_ID_REARMEMENT_HAUT, data, 3U);
}

void ParkingHighCan_Init(void)
{
    tx_head = 0U;
    tx_count = 0U;
    active = 0U;
    rpi_before = 0U;
    stop_seen = 0U;
    Noeud_DefinirObservateur(ParkingHighCan_Frame);
}

void ParkingHighCan_Frame(const TrameCan *frame)
{
    if ((frame->id >= CAN_ID_ARRET_HAUT) && (frame->id <= CAN_ID_ARRET_RPI))
    {
        ParkingHigh_Stop();
        stop_seen = 1U;
    }
    else if ((frame->id == CAN_ID_ELEVATION_CMD) || (frame->id == CAN_ID_ROTATION_CMD) || (frame->id == CAN_ID_BRAS_CMD))
    {
        command(frame);
    }
    else if (frame->id == CAN_ID_REARMEMENT_CMD)
    {
        rearm(frame);
    }
}

void ParkingHighCan_Task(void)
{
    uint8_t rpi = Noeud_RpiEnLigne() ? 1U : 0U;

    stop_seen = 0U;                                     /* ParkingHigh_Process vient de passer */
    if ((rpi_before != 0U) && (rpi == 0U) && (ParkingHigh_IsBusy() != 0U))   /* perte du RPi pendant un mouvement (ESA-22) : arrêt, réarmement obligatoire */
    {
        const uint8_t stop[3] = { 4U, 7U, 1U };         /* même format que la Borne (Sedrick) : RPi perdu */
        const uint8_t fault[4] = { 7U, 1U, 2U, 0U };

        ParkingHigh_Stop();
        stop_seen = 1U;
        send(CAN_ID_ARRET_HAUT, stop, 3U);
        send(CAN_ID_DEFAUT_HAUT, fault, 4U);
    }
    rpi_before = rpi;

    report_end();

    while ((tx_count > 0U) && CanEsa_Envoyer(tx_queue[tx_head].id, tx_queue[tx_head].data, tx_queue[tx_head].dlc))
    {
        tx_head = (uint8_t)((tx_head + 1U) % TX_QUEUE_SIZE);
        tx_count--;
    }
}
