/*
 * essai_rampe.c
 *
 *  Created on: 4 déc. 2026
 *      Author: William MacDonald (T06)
 *
 * Voir essai_rampe.h.
 */

#include "essai_rampe.h"
#include "t06_rampe.h"
#include "t06_feu.h"
#include "console.h"
#include "esa_can.h"
#include "esa_can_ids.h"
#include "main.h"
#include <stdlib.h>
#include <string.h>

static uint8_t s_mikrobus = 0u;

void EssaiRampe_DefinirMikroBus(uint8_t mikrobus)
{
    s_mikrobus = mikrobus;
}

static const char *nom_etat(T06_Etat e)
{
    switch (e)
    {
        case T06_PRESENCE: return "PRESENCE";
        case T06_ABSENCE:  return "absence";
        default:           return "inconnu";
    }
}

bool EssaiRampe_Envoyer(uint16_t id, const uint8_t *data, uint8_t dlc)
{
    bool ok = CanEsa_Envoyer(id, data, dlc);

    if ((id == CAN_ID_IR_ENTREE_CHANGEMENT) && (dlc == 3u))
    {
        Console_Printf("-> 0x310 IR_ENTREE_CHANGEMENT : rampe %s (evenement %u)%s\r\n",
                       (data[1] == 1u) ? "PRESENCE" : "absence", data[2], ok ? "" : "  ERREUR : non envoyee");
    }
    else if ((id == CAN_ID_IR_ENTREE_COMPLET) && (dlc == 3u))
    {
        Console_Printf("-> 0x311 IR_ENTREE_COMPLET : rampe %s, evenements %u, %s%s\r\n",
                       (data[0] == 1u) ? "PRESENCE" : "absence", data[1],
                       (data[2] == 1u) ? "VALIDE" : "NON FIABLE", ok ? "" : "  ERREUR : non envoyee");
    }
    return ok;
}

void EssaiRampe_Aide(void)
{
    Console_Ecrire("  rampe                            T06 : detecteur IR de la rampe (PCB-09)\r\n"
                   "  rampe brut                       port 0 emetteur eteint / allume (# = porteuse)\r\n"
                   "  rampe canal <0-7>                sortie S du TMUX1308 reliee a IR_PWM\r\n"
                   "  rampe bit <0-7>                  bit P0.x relie a IR_OUT\r\n"
                   "  rampe sens reflexion | faisceau  vehicule = porteuse recue | faisceau coupe\r\n"
                   "  rampe lire                       comme 0x302 [2] recue : envoie 0x311\r\n"
                   "  rampe feu auto|vert|rouge|eteint feu de la rampe (auto = selon l'IR)\r\n");
}

static const char *nom_feu(T06F_Affichage a)
{
    switch (a)
    {
        case T06F_VERT:             return "vert";
        case T06F_ROUGE:            return "rouge";
        case T06F_ROUGE_CLIGNOTANT: return "rouge clignotant";
        default:                    return "eteint";
    }
}

static void cmd_etat(void)
{
    uint8_t canal, bit;
    bool reflexion;
    T06R_LireCablage(&canal, &bit, &reflexion);
    T06R_Stats s = T06R_LireStats();

    Console_Printf("Rampe : %s, %s%s | evenements %u\r\n", nom_etat(T06R_LireEtat()),
                   T06R_EstValide() ? "VALIDE" : "NON FIABLE", T06R_Parasite() ? ", PARASITE" : "",
                   T06R_Compteur());
    Console_Printf("  PCB-04 : %s\r\n",
                   (s_mikrobus == 1u) ? "MikroBus 1 (I2C3 PA8/PC9, PWM TIM3 CH4 / PB1)" :
                   (s_mikrobus == 2u) ? "MikroBus 2 (I2C1 PB6/PB9, PWM TIM2 CH2 / PA1)" :
                                        "AUCUNE trouvee au demarrage (essais sur le MikroBus 2)");
    Console_Printf("  cablage : emetteur S%u, recepteur P0.%u, sens %s\r\n", canal, bit,
                   reflexion ? "reflexion (porteuse recue = vehicule)" : "faisceau coupe (pas de porteuse = vehicule)");
    Console_Printf("  %lu cycles, %lu erreurs I2C, %lu parasites | %lu x 0x310, %lu x 0x311, %lu non envoyees\r\n",
                   (unsigned long)s.cycles, (unsigned long)s.erreurs_carte, (unsigned long)s.parasites,
                   (unsigned long)s.changements, (unsigned long)s.complets, (unsigned long)s.trames_non_envoyees);
    Console_Printf("  feu : %s (%s), %lu erreurs d'ecriture\r\n", nom_feu(T06F_LireAffichage()),
                   (T06F_LireMode() == T06F_AUTO) ? "automatique" : "FORCE", (unsigned long)T06F_ErreursEcriture());
}

static void ligne_port(const char *titre, uint8_t niveaux)
{
    char texte[9];
    for (uint8_t r = 0u; r < 8u; r++)
    {
        texte[r] = (((niveaux >> r) & 1u) == 0u) ? '#' : '.';
    }
    texte[8] = '\0';
    Console_Printf("    %-18s %s\r\n", titre, texte);
}

static void cmd_brut(void)
{
    uint8_t canal, bit, ambiant, mesure;
    bool reflexion;
    T06R_LireCablage(&canal, &bit, &reflexion);
    T06R_LireBruts(&ambiant, &mesure);

    Console_Ecrire("# = niveau bas (porteuse recue). P0.1 / P0.2 : feu vert / rouge (sorties, # = allume).\r\n"
                   "P0.5-P0.7 : capteurs d'etage (pas la rampe).\r\n");
    Console_Printf("Recepteur attendu sur P0.%u, emetteur S%u.\r\n", bit, canal);
    Console_Ecrire("    port 0             01234567\r\n");
    ligne_port("emetteur eteint", ambiant);
    ligne_port("emetteur allume", mesure);
    Console_Ecrire("Reflexion : '#' allume seulement avec un objet devant. Faisceau : '#' allume seulement sans objet.\r\n"
                   "Aucun '#' dans les deux cas : mauvais canal (rampe canal N) ou mauvais bit (rampe bit N).\r\n");
}

static bool lire_0_7(const char *texte, uint8_t *valeur)
{
    if ((texte[0] < '0') || (texte[0] > '7') || (texte[1] != '\0'))
    {
        return false;
    }
    *valeur = (uint8_t)(texte[0] - '0');
    return true;
}

static void appliquer(uint8_t canal, uint8_t bit, bool reflexion)
{
    if (!T06R_ChoisirCablage(canal, bit, reflexion, HAL_GetTick()))
    {
        Console_Ecrire("ERREUR : detection de la rampe non initialisee (ESSAI_RAMPE dans main.c ?)\r\n");
        return;
    }
    Console_Printf("Rampe : emetteur S%u, recepteur P0.%u, sens %s. Detection redemarree.\r\n"
                   "A reporter dans t06_rampe.h (T06R_CANAL_EMETTEUR, T06R_BIT_RECEPTEUR, "
                   "T06R_PRESENCE_SI_PORTEUSE) une fois valide.\r\n",
                   canal, bit, reflexion ? "reflexion" : "faisceau");
}

bool EssaiRampe_Executer(char **j, uint8_t n)
{
    if (strcmp(j[0], "rampe") != 0)
    {
        return false;
    }

    uint8_t canal, bit, valeur;
    bool reflexion;
    T06R_LireCablage(&canal, &bit, &reflexion);

    if (n == 1u)
    {
        cmd_etat();
    }
    else if ((n == 2u) && (strcmp(j[1], "brut") == 0))
    {
        cmd_brut();
    }
    else if ((n == 2u) && (strcmp(j[1], "lire") == 0))
    {
        uint8_t cible = 2u;
        T06R_TraiterTrame(CAN_ID_IR_LECTURE_CMD, 1u, &cible);
    }
    else if ((n == 3u) && (strcmp(j[1], "feu") == 0) &&
             ((strcmp(j[2], "auto") == 0) || (strcmp(j[2], "vert") == 0) ||
              (strcmp(j[2], "rouge") == 0) || (strcmp(j[2], "eteint") == 0)))
    {
        T06F_Mode mode = (strcmp(j[2], "vert") == 0)   ? T06F_FORCE_VERT :
                         (strcmp(j[2], "rouge") == 0)  ? T06F_FORCE_ROUGE :
                         (strcmp(j[2], "eteint") == 0) ? T06F_FORCE_ETEINT : T06F_AUTO;
        T06F_Forcer(mode);
        Console_Printf("Feu de la rampe : %s\r\n", (mode == T06F_AUTO) ? "automatique (selon l'IR)" : j[2]);
    }
    else if ((n == 3u) && (strcmp(j[1], "canal") == 0) && lire_0_7(j[2], &valeur))
    {
        appliquer(valeur, bit, reflexion);
    }
    else if ((n == 3u) && (strcmp(j[1], "bit") == 0) && lire_0_7(j[2], &valeur))
    {
        appliquer(canal, valeur, reflexion);
    }
    else if ((n == 3u) && (strcmp(j[1], "sens") == 0) &&
             ((strcmp(j[2], "reflexion") == 0) || (strcmp(j[2], "faisceau") == 0)))
    {
        appliquer(canal, bit, strcmp(j[2], "reflexion") == 0);
    }
    else
    {
        Console_Ecrire("Usage : rampe | rampe brut | rampe lire | rampe canal <0-7> | rampe bit <0-7>\r\n"
                       "        rampe sens reflexion | rampe sens faisceau | rampe feu auto|vert|rouge|eteint\r\n");
    }
    return true;
}
