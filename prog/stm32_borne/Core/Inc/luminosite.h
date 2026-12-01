/**
 * @file    luminosite.h
 * @brief   T01 - Mesure de la luminosité ambiante et envoi par CAN (STM32 Borne).
 *
 * Photorésistance NORPS-12 (PCB-07) → diviseur 0-3 V → PC5 (ADC1_IN15, 12 bits).
 * Plus de lumière = valeur ADC plus grande.
 *
 * Protocole CAN v1.6 :
 *   LUMINOSITE_ETAT 0x320 (Borne → RPi) : DB0 = bits 7-0, DB1 = bits 15-8 (0-4095)
 *   SYNCHRO_CMD     0x080 (RPi → Borne) : 0x01 capteurs ou 0x03 tous → envoi immédiat
 *
 * Interface T01 v1.1, §7 : mesure toutes les 500 ms sans bloquer, envoi si la
 * variation dépasse le seuil, toutes les 60 s et sur synchronisation. Une mesure
 * invalide n'est jamais transmise.
 *
 * Projet ESA - 243-557 - Automne 2026
 */
#ifndef LUMINOSITE_H
#define LUMINOSITE_H

#include <stdbool.h>
#include <stdint.h>

/* --- Identifiants CAN (protocole v1.6) --- */
#define CAN_ID_SYNCHRO_CMD        0x080u   /* RPi → contrôleurs */
#define CAN_ID_LUMINOSITE_ETAT    0x320u   /* Borne → RPi       */

/* --- Paramètres (à ajuster sur banc) --- */
#define LUM_PERIODE_MESURE_MS     500u     /* une conversion ADC toutes les 500 ms     */
#define LUM_PERIODE_SYNCHRO_MS    60000u   /* envoi même sans variation : 60 s          */
#define LUM_SEUIL_ADC             100u     /* variation minimale pour un envoi (≈ 2,4 %) */
#define LUM_DELAI_CONVERSION_MS   10u      /* au-delà : conversion bloquée = erreur     */
#define LUM_ADC_MAX               4095u    /* 12 bits                                   */

void     Luminosite_Init(void);
void     Luminosite_Task(void);              /* à appeler à chaque tour du while(1)    */
uint16_t Luminosite_LireADC(void);           /* dernière mesure valide (0-4095)        */
bool     Luminosite_MesureValide(void);      /* false avant la 1re mesure ou après une erreur */
void     Luminosite_ForcerTransmission(void);
void     Luminosite_TraiterSynchroCAN(const uint8_t *data, uint8_t dlc);   /* 0x080 */
uint32_t Luminosite_NbErreurs(void);         /* erreurs ADC depuis le démarrage        */

#endif /* LUMINOSITE_H */
