/**
 * Adaptation et intégration : Sedrick Noiseux, 2026-12-02.
 * Nouveau raccord Borne : T01/T05 d'Edwin, T07 de William, CAN unique.
 * Heartbeat, surveillance du RPi, arrêt verrouillé et réarmement LOCAL.
 * Ne certifie pas les conditions mécaniques des autres STM32.
 */
#include "noeud_borne.h"
#include "esa_can_ids.h"
#include "impression.h"
#include "luminosite.h"
#include "t07_del.h"

#define PERIODE_HEARTBEAT_MS 500u
#define ABSENCE_RPI_MS 1500u
/* Codes locaux DEFAUT_BORNE : fonction CAN (7), sévérité critique (2). */
#define DEFAUT_RPI_ABSENT 1u
#define DEFAUT_RECEPTION 2u
#define DEFAUT_BUS_CAN 3u
#define DEFAUT_INIT_DEL 4u

static bool s_verrouille, s_t07_pret, s_rpi_vu;
static bool s_arret_a_envoyer, s_defaut_a_envoyer;
static uint8_t s_compteur, s_compteur_rpi, s_defaut;
static uint32_t s_dernier_heartbeat, s_dernier_rpi, s_rx_perdues;

bool NoeudBorne_RpiEnLigne(void)
{
    return s_rpi_vu && (uint32_t)(HAL_GetTick() - s_dernier_rpi) < ABSENCE_RPI_MS;
}

bool NoeudBorne_Verrouille(void) { return s_verrouille; }

uint8_t NoeudBorne_Etat(void)
{
    if (!s_t07_pret) { return HEARTBEAT_ETAT_DEFAUT; }
    if (s_verrouille) { return HEARTBEAT_ETAT_ARRET_VERROUILLE; }
    return Impression_EstOccupee() ? HEARTBEAT_ETAT_OCCUPE : HEARTBEAT_ETAT_PRET;
}

static void verrouiller(void)
{
    if (!s_verrouille)
    {
        s_verrouille = true;
        Impression_Verrouiller(true);
        T07_InvaliderPlaces();  /* jaune clignotant ; éclairage du dessous conservé */
    }
}

static void defaut_local(uint8_t code)
{
    verrouiller();
    if (s_defaut != code)
    {
        s_defaut = code;
        s_arret_a_envoyer = true;
        s_defaut_a_envoyer = true;
    }
}

static void surveiller(void)
{
    CanBorne_Stats stats = CanBorne_LireStats();
    if (stats.rx_perdues != s_rx_perdues)
    {
        s_rx_perdues = stats.rx_perdues;
        defaut_local(DEFAUT_RECEPTION);
    }
    if (CanBorne_CommunicationBloquee()) { defaut_local(DEFAUT_BUS_CAN); }
    else if (s_rpi_vu && !NoeudBorne_RpiEnLigne()) { defaut_local(DEFAUT_RPI_ABSENT); }
    T07_SignalerRpi(NoeudBorne_RpiEnLigne());
}

void NoeudBorne_Init(SPI_HandleTypeDef *hspi)
{
    s_verrouille = s_rpi_vu = false;
    s_arret_a_envoyer = s_defaut_a_envoyer = false;
    s_compteur = s_compteur_rpi = s_defaut = 0u;
    s_rx_perdues = CanBorne_LireStats().rx_perdues;
    s_dernier_rpi = HAL_GetTick();
    s_dernier_heartbeat = HAL_GetTick() - PERIODE_HEARTBEAT_MS;
    /* Configuration explicite : impossible de compiler par mégarde le rôle BAS. */
    s_t07_pret = T07_Init(&T07_CONFIG_BORNE, hspi, CanBorne_Envoyer);
    if (!s_t07_pret) { defaut_local(DEFAUT_INIT_DEL); }
}

static void rearmer(const TrameCan *trame)
{
    if (trame->dlc == 0u) { return; }
    /* Motifs 0x053 : 1 format, 2 heartbeat absent/périmé, 3 CAN, 4 DEL, 5 UART. */
    uint8_t raison = 0u;
    if (trame->dlc != 2u || trame->data[1] != 1u) { raison = 1u; }
    else if (!NoeudBorne_RpiEnLigne()) { raison = 2u; }
    else if (CanBorne_CommunicationBloquee() || s_arret_a_envoyer || s_defaut_a_envoyer)
    { raison = 3u; }
    else if (!s_t07_pret) { raison = 4u; }
    else if (!Impression_PeutRearmer()) { raison = 5u; }
    uint8_t reponse[3] = {trame->data[0], raison == 0u ? 1u : 0u, raison};
    if (CanBorne_Envoyer(CAN_ID_REARMEMENT_BORNE, reponse, sizeof reponse) && raison == 0u)
    {
        s_verrouille = false;
        s_defaut = 0u;
        Impression_Verrouiller(false);
        /* Aucune ancienne impression ni ancienne couleur de place n'est rejouée. */
    }
}

static void refuser_del(const TrameCan *trame)
{
    if (trame->dlc == 0u) { return; }
    uint8_t valeur = trame->dlc >= 2u ? trame->data[1] : 0u;
    uint16_t reponse;
    if (trame->id == CAN_ID_DEL_PLACE_CMD)
    {
        if (valeur >= 1u && valeur <= 7u) { return; }
        reponse = CAN_ID_DEL_PLACES_8_14_ETAT;
    }
    else
    {
        if (trame->dlc >= 2u && (valeur == 0u || valeur == 2u)) { return; }
        reponse = CAN_ID_ECLAIRAGE_NIV1_ETAT;
    }
    uint8_t data[3] = {trame->data[0], valeur, 0u};
    (void)CanBorne_Envoyer(reponse, data, sizeof data);
}

void NoeudBorne_TraiterTrame(const TrameCan *trame)
{
    if (trame == NULL || trame->dlc > 8u) { return; }
    if (trame->id >= CAN_ID_ARRET_HAUT && trame->id <= CAN_ID_ARRET_RPI)
    {
        if (trame->dlc == 3u) { verrouiller(); }
        return;
    }
    if (trame->id == CAN_ID_HEARTBEAT_RPI)
    {
        if (trame->dlc == 2u && trame->data[1] <= HEARTBEAT_ETAT_DEFAUT &&
            (!s_rpi_vu || trame->data[0] != s_compteur_rpi))
        {
            s_rpi_vu = true;
            s_compteur_rpi = trame->data[0];
            s_dernier_rpi = HAL_GetTick();
            T07_SignalerRpi(true);
        }
        return;
    }
    surveiller();  /* un ordre tardif n'échappe pas au délai de perte du RPi */
    switch (trame->id)
    {
    case CAN_ID_REARMEMENT_CMD: rearmer(trame); break;
    case CAN_ID_IMPRESSION_CMD:
        Impression_TraiterCommandeCAN(trame->data, trame->dlc); break;
    case CAN_ID_IMPRESSION_DATE:
        Impression_TraiterDateCAN(trame->data, trame->dlc); break;
    case CAN_ID_SYNCHRO_CMD:
        Luminosite_TraiterSynchroCAN(trame->data, trame->dlc); break;
    case CAN_ID_DEL_PLACE_CMD:
    case CAN_ID_ECLAIRAGE_CMD:
        if (s_verrouille) { refuser_del(trame); }
        else { T07_TraiterTrame(trame->id, trame->dlc, trame->data); }
        break;
    default: break;
    }
}

void NoeudBorne_Task(void)
{
    CanBorne_Task();
    TrameCan trame;
    /* Charge bornée : les tâches UART, ADC, DEL et heartbeat progressent toujours. */
    for (uint8_t i = 0u; i < 32u && CanBorne_Recevoir(&trame); i++)
    {
        NoeudBorne_TraiterTrame(&trame);
    }
    surveiller();
    Impression_Task();
    Luminosite_Task();
    T07_Tache(HAL_GetTick());
    if (s_arret_a_envoyer)
    {
        uint8_t arret[3] = {4u, 7u, s_defaut};
        if (CanBorne_Envoyer(CAN_ID_ARRET_BORNE, arret, sizeof arret))
        { s_arret_a_envoyer = false; }
    }
    if (s_defaut_a_envoyer)
    {
        uint8_t defaut[4] = {7u, s_defaut, 2u, 0u};
        if (CanBorne_Envoyer(CAN_ID_DEFAUT_BORNE, defaut, sizeof defaut))
        { s_defaut_a_envoyer = false; }
    }
    uint32_t maintenant = HAL_GetTick();
    if ((uint32_t)(maintenant - s_dernier_heartbeat) >= PERIODE_HEARTBEAT_MS)
    {
        uint8_t heartbeat[2] = {s_compteur, NoeudBorne_Etat()};
        if (CanBorne_Envoyer(CAN_ID_HEARTBEAT_BORNE, heartbeat, sizeof heartbeat))
        {
            s_compteur++;
            s_dernier_heartbeat = maintenant;
        }
    }
    CanBorne_Task();
}
