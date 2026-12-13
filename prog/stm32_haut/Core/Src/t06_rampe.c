/*
 * t06_rampe.c
 *
 *  Created on: 4 déc. 2026
 *      Author: William MacDonald (T06)
 *
 * Voir t06_rampe.h.
 */

#include "t06_rampe.h"
#include "esa_can_ids.h"
#include <stddef.h>
#include <string.h>

#if (T06R_CANAL_EMETTEUR > 7u) || (T06R_BIT_RECEPTEUR > 7u)
#error "T06R_CANAL_EMETTEUR et T06R_BIT_RECEPTEUR : 0 à 7"
#endif

#define DLC_ENTREE_CHANGEMENT  3u
#define DLC_ENTREE_COMPLET     3u
#define INDICE_RAMPE           0u      /* DB0 de 0x310 : un seul détecteur */
#define DLC_IR_LECTURE         1u
#define CIBLE_HAUT             2u
#define CIBLE_TOUS             0xFFu
#define DLC_SYNCHRO            1u
#define SYNCHRO_CAPTEURS       0x01u
#define SYNCHRO_TOUS           0x03u
#define AUCUN_EMETTEUR         (-1)

typedef enum
{
    PHASE_PAUSE = 0,     /* attente du prochain cycle, émetteur éteint */
    PHASE_AMBIANTE,      /* lecture sans émetteur */
    PHASE_ALLUMER,
    PHASE_ATTENDRE,
    PHASE_MESURER,
    PHASE_ETEINDRE       /* fin du cycle */
} Phase;

/* ---- Configuration ---- */
static const T06_Carte *s_carte = NULL;
static T06_EnvoyerTrame s_envoyer = NULL;
static uint8_t          s_canal;
static uint8_t          s_bit;
static bool             s_presence_si_porteuse;

/* ---- Cycle ---- */
static Phase    s_phase;
static uint32_t s_t_cycle;            /* début du cycle en cours */
static uint32_t s_t_allume;
static bool     s_erreur_cycle;       /* erreur de carte pendant le cycle en cours */
static bool     s_parasite;
static uint8_t  s_ambiant;
static uint8_t  s_mesure;

/* ---- Filtrage et validité ---- */
static T06_Etat s_confirme;
static T06_Etat s_candidat;
static uint8_t  s_compte;
static uint8_t  s_cycles_bons;
static uint8_t  s_cycles_mauvais;
static bool     s_valide;

/* ---- Trames ---- */
static uint32_t   s_t_init;
static bool       s_premier_complet;
static uint32_t   s_t_dernier_complet;
static uint8_t    s_compteur;
static T06R_Stats s_stats;

/* ---- Outils ---- */

static void envoyer(uint16_t id, const uint8_t *data, uint8_t dlc)
{
    if ((s_envoyer == NULL) || !s_envoyer(id, data, dlc))
    {
        s_stats.trames_non_envoyees++;
    }
}

static void envoyer_complet(void)
{
    uint8_t data[DLC_ENTREE_COMPLET] =
    {
        (s_confirme == T06_PRESENCE) ? 1u : 0u,
        s_compteur,
        s_valide ? 1u : 0u
    };
    envoyer(CAN_ID_IR_ENTREE_COMPLET, data, DLC_ENTREE_COMPLET);
    s_stats.complets++;
}

/* Sortie du TSSP4038 basse = porteuse reçue */
static bool porteuse_recue(uint8_t niveaux)
{
    return ((niveaux >> s_bit) & 1u) == 0u;
}

static void noter_erreur(void)
{
    s_stats.erreurs_carte++;
    s_erreur_cycle = true;
}

/* Une mesure filtrée ; une confirmation après la première envoie 0x310. */
static void filtrer(T06_Etat lu)
{
    if (lu == s_confirme)
    {
        s_candidat = lu;
        s_compte = 0u;
        return;
    }
    if (lu == s_candidat)
    {
        if (s_compte < 255u) { s_compte++; }
    }
    else
    {
        s_candidat = lu;
        s_compte = 1u;
    }
    if (s_compte < T06R_LECTURES_CONFIRMATION)
    {
        return;
    }

    bool premier = (s_confirme == T06_INCONNU);
    s_confirme = lu;
    s_compte = 0u;

    if (!premier && s_premier_complet)
    {
        s_compteur++;
        uint8_t data[DLC_ENTREE_CHANGEMENT] = { INDICE_RAMPE, (lu == T06_PRESENCE) ? 1u : 0u, s_compteur };
        envoyer(CAN_ID_IR_ENTREE_CHANGEMENT, data, DLC_ENTREE_CHANGEMENT);
        s_stats.changements++;
    }
}

static void fin_de_cycle(uint32_t maintenant_ms)
{
    s_stats.cycles++;

    if (!s_erreur_cycle && !s_parasite)
    {
        s_cycles_mauvais = 0u;
        if (s_cycles_bons < 255u) { s_cycles_bons++; }
    }
    else
    {
        s_cycles_bons = 0u;
        if (s_cycles_mauvais < 255u) { s_cycles_mauvais++; }
    }

    bool valide = s_valide;
    if (s_cycles_mauvais >= T06R_CYCLES_VALIDITE)
    {
        valide = false;
    }
    else if ((s_cycles_bons >= T06R_CYCLES_VALIDITE) && (s_confirme != T06_INCONNU))
    {
        valide = true;
    }
    bool changement_validite = (valide != s_valide);
    s_valide = valide;

    if (!s_premier_complet)
    {
        if (valide || ((uint32_t)(maintenant_ms - s_t_init) >= T06R_DELAI_MAX_VALIDATION_MS))
        {
            s_premier_complet = true;
            s_t_dernier_complet = maintenant_ms;
            envoyer_complet();
        }
    }
    else if (changement_validite)
    {
        s_t_dernier_complet = maintenant_ms;
        envoyer_complet();
    }
}

/* Détection remise à zéro (démarrage ou nouveau câblage) ; le compteur continue. */
static void redemarrer(uint32_t maintenant_ms)
{
    s_phase = PHASE_PAUSE;
    s_t_cycle = maintenant_ms;           /* 1er cycle après une période, émetteur éteint */
    s_erreur_cycle = false;
    s_parasite = false;
    s_ambiant = 0xFFu;
    s_mesure = 0xFFu;
    s_confirme = T06_INCONNU;
    s_candidat = T06_INCONNU;
    s_compte = 0u;
    s_cycles_bons = 0u;
    s_cycles_mauvais = 0u;
    s_valide = false;
    s_t_init = maintenant_ms;
    s_premier_complet = false;
    s_t_dernier_complet = maintenant_ms;

    if (!s_carte->choisir_emetteur(s_carte->ctx, AUCUN_EMETTEUR))
    {
        s_stats.erreurs_carte++;
    }
}

/* ---- Interface ---- */

bool T06R_Init(const T06_Carte *carte, T06_EnvoyerTrame envoyer_trame, uint32_t maintenant_ms)
{
    if ((carte == NULL) || (carte->choisir_emetteur == NULL) || (carte->lire_recepteurs == NULL))
    {
        return false;
    }
    s_carte = carte;
    s_envoyer = envoyer_trame;
    s_canal = T06R_CANAL_EMETTEUR;
    s_bit = T06R_BIT_RECEPTEUR;
    s_presence_si_porteuse = (T06R_PRESENCE_SI_PORTEUSE != 0);
    s_compteur = 0u;
    memset(&s_stats, 0, sizeof s_stats);
    redemarrer(maintenant_ms);
    return true;
}

void T06R_Tache(uint32_t maintenant_ms)
{
    if (s_carte == NULL)
    {
        return;
    }

    switch (s_phase)
    {
        case PHASE_PAUSE:
            if ((uint32_t)(maintenant_ms - s_t_cycle) < T06R_PERIODE_CYCLE_MS)
            {
                break;
            }
            s_t_cycle += T06R_PERIODE_CYCLE_MS;
            if ((uint32_t)(maintenant_ms - s_t_cycle) >= T06R_PERIODE_CYCLE_MS)
            {
                s_t_cycle = maintenant_ms;      /* gros retard de la boucle : on se recale */
            }
            s_erreur_cycle = false;
            s_phase = PHASE_AMBIANTE;
            /* fall through */

        case PHASE_AMBIANTE:
        {
            uint8_t niveaux = 0xFFu;
            if (!s_carte->lire_recepteurs(s_carte->ctx, &niveaux))
            {
                noter_erreur();
                s_phase = PHASE_ETEINDRE;
                break;
            }
            s_ambiant = niveaux;
            bool actif = porteuse_recue(niveaux);
            if (actif && !s_parasite) { s_stats.parasites++; }
            s_parasite = actif;
            s_phase = PHASE_ALLUMER;
            break;
        }

        case PHASE_ALLUMER:
            if (!s_carte->choisir_emetteur(s_carte->ctx, (int8_t)s_canal))
            {
                noter_erreur();
                s_phase = PHASE_ETEINDRE;
                break;
            }
            s_t_allume = maintenant_ms;
            s_phase = PHASE_ATTENDRE;
            break;

        case PHASE_ATTENDRE:
            if ((uint32_t)(maintenant_ms - s_t_allume) < T06R_DELAI_STABILISATION_MS)
            {
                break;
            }
            s_phase = PHASE_MESURER;
            /* fall through */

        case PHASE_MESURER:
        {
            uint8_t niveaux = 0xFFu;
            if (!s_carte->lire_recepteurs(s_carte->ctx, &niveaux))
            {
                noter_erreur();
            }
            else
            {
                s_mesure = niveaux;
                if (!s_parasite)             /* mesure douteuse si le récepteur était déjà actif */
                {
                    bool porteuse = porteuse_recue(niveaux);
                    bool present = s_presence_si_porteuse ? porteuse : !porteuse;
                    filtrer(present ? T06_PRESENCE : T06_ABSENCE);
                }
            }
            s_phase = PHASE_ETEINDRE;
            break;
        }

        case PHASE_ETEINDRE:
            if (!s_carte->choisir_emetteur(s_carte->ctx, AUCUN_EMETTEUR))
            {
                noter_erreur();
            }
            fin_de_cycle(maintenant_ms);
            s_phase = PHASE_PAUSE;
            break;

        default:
            s_phase = PHASE_ETEINDRE;
            break;
    }

    /* 0x311 périodique */
    if (s_premier_complet && ((uint32_t)(maintenant_ms - s_t_dernier_complet) >= T06R_PERIODE_COMPLET_MS))
    {
        s_t_dernier_complet = maintenant_ms;
        envoyer_complet();
    }
}

void T06R_TraiterTrame(uint16_t id, uint8_t dlc, const uint8_t *data)
{
    if ((s_carte == NULL) || (data == NULL))
    {
        return;
    }
    if ((id == CAN_ID_IR_LECTURE_CMD) && (dlc == DLC_IR_LECTURE) &&
        ((data[0] == CIBLE_HAUT) || (data[0] == CIBLE_TOUS)))
    {
        envoyer_complet();
    }
    else if ((id == CAN_ID_SYNCHRO_CMD) && (dlc == DLC_SYNCHRO) &&
             ((data[0] == SYNCHRO_CAPTEURS) || (data[0] == SYNCHRO_TOUS)))
    {
        envoyer_complet();                /* resynchronisation : aucun 0x310 artificiel */
    }
}

bool T06R_ChoisirCablage(uint8_t canal, uint8_t bit, bool presence_si_porteuse, uint32_t maintenant_ms)
{
    if ((s_carte == NULL) || (canal > 7u) || (bit > 7u))
    {
        return false;
    }
    s_canal = canal;
    s_bit = bit;
    s_presence_si_porteuse = presence_si_porteuse;
    redemarrer(maintenant_ms);
    return true;
}

void T06R_LireCablage(uint8_t *canal, uint8_t *bit, bool *presence_si_porteuse)
{
    if (canal != NULL)                { *canal = s_canal; }
    if (bit != NULL)                  { *bit = s_bit; }
    if (presence_si_porteuse != NULL) { *presence_si_porteuse = s_presence_si_porteuse; }
}

T06_Etat T06R_LireEtat(void)
{
    return s_confirme;
}

bool T06R_EstValide(void)
{
    return s_valide;
}

bool T06R_Parasite(void)
{
    return s_parasite;
}

void T06R_LireBruts(uint8_t *ambiant, uint8_t *mesure)
{
    if (ambiant != NULL) { *ambiant = s_ambiant; }
    if (mesure != NULL)  { *mesure = s_mesure; }
}

uint8_t T06R_Compteur(void)
{
    return s_compteur;
}

T06R_Stats T06R_LireStats(void)
{
    return s_stats;
}
