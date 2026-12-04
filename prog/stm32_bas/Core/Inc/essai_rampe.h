/*
 * essai_rampe.h
 *
 *  Created on: 4 déc. 2026
 *      Author: William MacDonald (T06)
 *
 * Essai du détecteur IR de la rampe (t06_rampe, STM32 HAUT) depuis la console
 * (commandes ajoutées à celles d'essai_t07, nœud HAUT seulement).
 *
 *   rampe                    état confirmé, validité, parasite, câblage, compteurs
 *   rampe brut               port 0 du TCA6416A lu émetteur éteint et émetteur allumé
 *                            (# = porteuse reçue) : sert à trouver le bit et le sens
 *   rampe canal <0-7>        sortie S du TMUX1308 reliée à IR_PWM (PCB-09 J1 broche 2)
 *   rampe bit <0-7>          bit P0.x relié à IR_OUT (PCB-09 J1 broche 3)
 *   rampe sens reflexion     véhicule = porteuse reçue
 *   rampe sens faisceau      véhicule = faisceau coupé
 *   rampe lire               comme une IR_LECTURE_CMD 0x302 [2] reçue : envoie 0x311
 *   rampe feu auto | vert | rouge | eteint
 *                            feu de la rampe : automatique (selon l'IR) ou forcé pour
 *                            vérifier le câblage (P0.1 vert, P0.2 rouge)
 * canal / bit / sens redémarrent la détection sans reflasher ; reporter ensuite les
 * bonnes valeurs dans t06_rampe.h.
 *
 * Les trames 0x310 / 0x311 envoyées par le module sont affichées (EssaiRampe_Envoyer).
 */

#ifndef INC_ESSAI_RAMPE_H_
#define INC_ESSAI_RAMPE_H_

#include <stdbool.h>
#include <stdint.h>

void EssaiRampe_Aide(void);
bool EssaiRampe_Executer(char **jetons, uint8_t n);   /* true si la commande est « rampe » */

/* main.c : MikroBus où la PCB-04 de la rampe a été trouvée au démarrage (1 ou 2, 0 = aucun). */
void EssaiRampe_DefinirMikroBus(uint8_t mikrobus);

/* À passer à T06R_Init à la place de CanEsa_Envoyer : envoie et affiche la trame. */
bool EssaiRampe_Envoyer(uint16_t id, const uint8_t *data, uint8_t dlc);

#endif /* INC_ESSAI_RAMPE_H_ */
