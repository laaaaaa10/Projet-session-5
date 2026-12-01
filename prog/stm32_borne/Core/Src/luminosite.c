/**
 * @file    luminosite.c
 * @brief   T01 - Mesure de la luminosité ambiante et envoi par CAN (voir luminosite.h).
 *
 * Fonctionnement non bloquant, en deux temps :
 *   1. toutes les 500 ms : HAL_ADC_Start() lance UNE conversion ;
 *   2. aux tours suivants : on lit le résultat seulement quand le drapeau EOC
 *      (fin de conversion) est levé ; aucune attente dans la boucle principale.
 *
 * Projet ESA - 243-557 - Automne 2026
 */
#include "luminosite.h"
#include "can_borne.h"
#include "main.h"

extern ADC_HandleTypeDef hadc1;          /* créé par CubeMX dans main.c (PC5 = IN15) */

static uint16_t s_mesure            = 0u;     /* dernière mesure VALIDE                 */
static bool     s_mesure_valide     = false;
static bool     s_conversion_en_cours = false;
static uint32_t s_t_mesure          = 0u;     /* début de la dernière conversion (ms)   */
static uint32_t s_t_envoi           = 0u;     /* dernier envoi 0x320 réussi (ms)        */
static uint16_t s_derniere_envoyee  = 0u;
static bool     s_deja_envoyee      = false;
static bool     s_envoi_force       = false;  /* synchronisation demandée               */
static uint32_t s_erreurs           = 0u;

/* Écart absolu entre deux mesures */
static uint16_t ecart(uint16_t a, uint16_t b)
{
    return (a > b) ? (uint16_t)(a - b) : (uint16_t)(b - a);
}

/* Marque la mesure comme invalide : elle ne sera pas transmise */
static void signaler_erreur(void)
{
    s_erreurs++;
    s_mesure_valide = false;
}

/* Envoie LUMINOSITE_ETAT ; false si les boîtes d'émission CAN sont pleines (réessai au tour suivant) */
static bool envoyer(uint16_t adc)
{
    uint8_t data[2];
    data[0] = (uint8_t)(adc & 0xFFu);          /* DB0 : bits 7-0  */
    data[1] = (uint8_t)((adc >> 8) & 0xFFu);   /* DB1 : bits 15-8 */

    if (!CanBorne_Envoyer(CAN_ID_LUMINOSITE_ETAT, data, 2u))
    {
        return false;
    }
    s_derniere_envoyee = adc;
    s_deja_envoyee     = true;
    s_envoi_force      = false;
    s_t_envoi          = HAL_GetTick();
    return true;
}

void Luminosite_Init(void)
{
    s_mesure_valide       = false;
    s_conversion_en_cours = false;
    s_deja_envoyee        = false;
    s_envoi_force         = false;
    s_erreurs             = 0u;
    s_t_mesure = HAL_GetTick() - LUM_PERIODE_MESURE_MS;   /* 1re mesure tout de suite */
}

void Luminosite_Task(void)
{
    uint32_t maintenant = HAL_GetTick();

    /* 1. Lancer une conversion toutes les 500 ms */
    if (!s_conversion_en_cours && (maintenant - s_t_mesure) >= LUM_PERIODE_MESURE_MS)
    {
        s_t_mesure = maintenant;
        if (HAL_ADC_Start(&hadc1) == HAL_OK)
        {
            s_conversion_en_cours = true;
        }
        else
        {
            signaler_erreur();
        }
    }

    /* 2. Lire le résultat dès qu'il est prêt (sans attendre) */
    if (s_conversion_en_cours)
    {
        if (__HAL_ADC_GET_FLAG(&hadc1, ADC_FLAG_EOC))
        {
            uint32_t valeur = HAL_ADC_GetValue(&hadc1);    /* la lecture efface EOC */
            s_conversion_en_cours = false;
            if (valeur <= LUM_ADC_MAX)
            {
                s_mesure        = (uint16_t)valeur;
                s_mesure_valide = true;
            }
            else
            {
                signaler_erreur();
            }
        }
        else if ((maintenant - s_t_mesure) > LUM_DELAI_CONVERSION_MS)
        {
            HAL_ADC_Stop(&hadc1);                           /* conversion bloquée */
            s_conversion_en_cours = false;
            signaler_erreur();
        }
    }

    /* 3. Décider l'envoi (jamais une mesure invalide) */
    if (!s_mesure_valide)
    {
        return;
    }
    if (s_envoi_force
        || !s_deja_envoyee
        || ecart(s_mesure, s_derniere_envoyee) > LUM_SEUIL_ADC
        || (maintenant - s_t_envoi) >= LUM_PERIODE_SYNCHRO_MS)
    {
        (void)envoyer(s_mesure);
    }
}

uint16_t Luminosite_LireADC(void)
{
    return s_mesure;
}

bool Luminosite_MesureValide(void)
{
    return s_mesure_valide;
}

void Luminosite_ForcerTransmission(void)
{
    s_envoi_force = true;            /* envoyée au prochain tour avec une mesure valide */
}

void Luminosite_TraiterSynchroCAN(const uint8_t *data, uint8_t dlc)
{
    /* SYNCHRO_CMD : DLC 1 ; 0x01 = capteurs, 0x03 = tous les états */
    if (dlc == 1u && (data[0] == 0x01u || data[0] == 0x03u))
    {
        Luminosite_ForcerTransmission();
    }
}

uint32_t Luminosite_NbErreurs(void)
{
    return s_erreurs;
}
