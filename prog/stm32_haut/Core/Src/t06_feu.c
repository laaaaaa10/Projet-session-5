/*
 * t06_feu.c
 *
 *  Created on: 4 déc. 2026
 *      Author: William MacDonald (T06)
 *
 * Voir t06_feu.h.
 */

#include "t06_feu.h"
#include "t06_rampe.h"
#include <stddef.h>

static T06F_EcrirePort s_ecrire = NULL;
static void           *s_ctx = NULL;
static T06F_Mode       s_mode;
static T06F_Affichage  s_affichage;
static uint32_t        s_t_affichage;      /* début de l'affichage en cours (phase du clignotement) */
static bool            s_ecrit;            /* s_niveaux_ecrits est vraiment sur la carte */
static uint8_t         s_niveaux_ecrits;
static bool            s_attente_essai;    /* dernier essai raté : attendre avant de réessayer */
static uint32_t        s_t_echec;
static uint32_t        s_erreurs;

static T06F_Affichage affichage_voulu(void)
{
    switch (s_mode)
    {
        case T06F_FORCE_ETEINT: return T06F_ETEINT;
        case T06F_FORCE_VERT:   return T06F_VERT;
        case T06F_FORCE_ROUGE:  return T06F_ROUGE;
        default:                break;
    }
    T06_Etat etat = T06R_LireEtat();
    if (!T06R_EstValide() || (etat == T06_INCONNU))
    {
        return T06F_ROUGE_CLIGNOTANT;
    }
    return (etat == T06_PRESENCE) ? T06F_ROUGE : T06F_VERT;
}

bool T06F_Init(T06F_EcrirePort ecrire, void *ctx, uint32_t maintenant_ms)
{
    if (ecrire == NULL)
    {
        return false;
    }
    s_ecrire = ecrire;
    s_ctx = ctx;
    s_mode = T06F_AUTO;
    s_affichage = T06F_ETEINT;
    s_t_affichage = maintenant_ms;
    s_ecrit = false;
    s_niveaux_ecrits = T06F_NIVEAUX_ETEINTS;
    s_attente_essai = false;
    s_t_echec = maintenant_ms;
    s_erreurs = 0u;
    return true;
}

void T06F_Tache(uint32_t maintenant_ms)
{
    if (s_ecrire == NULL)
    {
        return;
    }

    T06F_Affichage voulu = affichage_voulu();
    if (voulu != s_affichage)
    {
        s_affichage = voulu;
        s_t_affichage = maintenant_ms;      /* le clignotement commence allumé */
    }

    bool vert = (voulu == T06F_VERT);
    bool rouge = (voulu == T06F_ROUGE) ||
                 ((voulu == T06F_ROUGE_CLIGNOTANT) &&
                  ((((uint32_t)(maintenant_ms - s_t_affichage) / T06F_DEMI_PERIODE_CLIGNOTEMENT_MS) % 2u) == 0u));

    uint8_t niveaux = T06F_NIVEAUX_ETEINTS;
    if (vert)  { niveaux &= (uint8_t)~(1u << T06F_BIT_VERT); }
    if (rouge) { niveaux &= (uint8_t)~(1u << T06F_BIT_ROUGE); }

    if (s_ecrit && (niveaux == s_niveaux_ecrits))
    {
        return;                              /* rien n'a changé : aucun accès I2C */
    }
    if (s_attente_essai && ((uint32_t)(maintenant_ms - s_t_echec) < T06F_DELAI_NOUVEL_ESSAI_MS))
    {
        return;
    }
    if (s_ecrire(s_ctx, niveaux))
    {
        s_niveaux_ecrits = niveaux;
        s_ecrit = true;
        s_attente_essai = false;
    }
    else
    {
        s_erreurs++;
        s_ecrit = false;                     /* état de la carte inconnu : réécrire */
        s_attente_essai = true;
        s_t_echec = maintenant_ms;
    }
}

void T06F_Forcer(T06F_Mode mode)
{
    if (mode <= T06F_FORCE_ROUGE)
    {
        s_mode = mode;
    }
}

T06F_Mode T06F_LireMode(void)
{
    return s_mode;
}

T06F_Affichage T06F_LireAffichage(void)
{
    return s_affichage;
}

uint32_t T06F_ErreursEcriture(void)
{
    return s_erreurs;
}
