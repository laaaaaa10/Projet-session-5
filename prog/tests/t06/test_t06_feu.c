/*
 * Tests sur PC du feu de la rampe (t06_feu.c). L'état du détecteur (t06_rampe) est
 * simulé ici ; le port 0 du TCA6416A est un faux qui peut échouer.
 */
#include <stdio.h>
#include "t06_feu.h"
#include "t06_rampe.h"

/* ---- Faux détecteur ---- */
static T06_Etat etat = T06_INCONNU;
static bool valide = false;
T06_Etat T06R_LireEtat(void) { return etat; }
bool T06R_EstValide(void) { return valide; }

/* ---- Faux port 0 ---- */
static uint8_t port = 0xFF;
static int ecritures = 0, essais = 0;
static bool panne = false;
static int ctx_bon = 0;
static bool ecrire(void *ctx, uint8_t niveaux)
{
    essais++;
    if (ctx != &ctx_bon) return false;
    if (panne) return false;
    port = niveaux;
    ecritures++;
    return true;
}

static uint32_t maintenant = 0;
static void tourner(uint32_t ms) { for (uint32_t i = 0; i < ms; i++) { T06F_Tache(maintenant); T06F_Tache(maintenant); maintenant++; } }

#define VERT_ALLUME   (((port >> T06F_BIT_VERT) & 1u) == 0u)
#define ROUGE_ALLUME  (((port >> T06F_BIT_ROUGE) & 1u) == 0u)
#define AUTRES_HAUTS  ((port | T06F_MASQUE_SORTIES) == 0xFFu)

static int echecs = 0, total = 0;
#define VERIFIE(cond, msg) do { total++; if (!(cond)) { echecs++; printf("ECHEC : %s (ligne %d)\n", msg, __LINE__); } } while (0)

int main(void)
{
    VERIFIE(T06F_MASQUE_SORTIES == 0x06u, "feu sur P0.1 et P0.2");
    T06F_Tache(0);
    VERIFIE(essais == 0, "rien avant T06F_Init");
    VERIFIE(!T06F_Init(NULL, &ctx_bon, 0), "init sans fonction d'écriture refusée");

    /* ===== Démarrage : état inconnu → rouge clignotant ===== */
    VERIFIE(T06F_Init(ecrire, &ctx_bon, maintenant), "init");
    VERIFIE(essais == 0, "init n'écrit rien");
    tourner(1);
    VERIFIE(ecritures == 1 && ROUGE_ALLUME && !VERT_ALLUME && AUTRES_HAUTS, "démarrage : rouge allumé, vert éteint");
    VERIFIE(T06F_LireAffichage() == T06F_ROUGE_CLIGNOTANT, "démarrage : rouge clignotant");
    tourner(499);
    VERIFIE(ROUGE_ALLUME && ecritures == 1, "rouge allumé pendant 500 ms, sans réécriture");
    tourner(1);
    VERIFIE(!ROUGE_ALLUME && !VERT_ALLUME && ecritures == 2, "puis éteint 500 ms");
    tourner(500);
    VERIFIE(ROUGE_ALLUME && ecritures == 3, "puis rallumé : 1 Hz");

    /* ===== Rampe libre et fiable → vert fixe ===== */
    etat = T06_ABSENCE; valide = true;
    tourner(1);
    VERIFIE(VERT_ALLUME && !ROUGE_ALLUME && AUTRES_HAUTS, "libre : vert");
    int e = ecritures;
    tourner(10000);
    VERIFIE(ecritures == e, "vert stable : aucune écriture pendant 10 s");

    /* ===== Véhicule → rouge fixe ===== */
    etat = T06_PRESENCE;
    tourner(1);
    VERIFIE(ROUGE_ALLUME && !VERT_ALLUME, "présence : rouge");
    e = ecritures;
    tourner(3000);
    VERIFIE(ecritures == e && ROUGE_ALLUME, "rouge fixe, sans clignoter");
    etat = T06_ABSENCE;
    tourner(1);
    VERIFIE(VERT_ALLUME && !ROUGE_ALLUME, "véhicule parti : vert");

    /* ===== Détecteur non fiable (même si l'état dit absence) → rouge clignotant ===== */
    valide = false;
    tourner(1);
    VERIFIE(ROUGE_ALLUME && !VERT_ALLUME, "non fiable : rouge allumé tout de suite");
    tourner(500);
    VERIFIE(!ROUGE_ALLUME && !VERT_ALLUME, "non fiable : clignote");
    valide = true;
    tourner(1);
    VERIFIE(VERT_ALLUME && !ROUGE_ALLUME, "fiable de nouveau : vert");

    /* ===== Panne I2C : réessais espacés, puis rattrapage ===== */
    panne = true;
    etat = T06_PRESENCE;
    int avant = essais;
    tourner(1000);
    int essais_panne = essais - avant;
    printf("Essais d'écriture pendant 1 s de panne : %d\n", essais_panne);
    VERIFIE(essais_panne >= 9 && essais_panne <= 11, "panne : un essai toutes les 100 ms");
    VERIFIE(T06F_ErreursEcriture() == (uint32_t)essais_panne, "erreurs comptées");
    panne = false;
    tourner(101);
    VERIFIE(ROUGE_ALLUME && !VERT_ALLUME, "après la panne : rouge écrit");

    /* Panne courte sans changement d'affichage : réécrit quand même (état de la carte inconnu) */
    etat = T06_ABSENCE;
    tourner(1);
    panne = true; etat = T06_PRESENCE; tourner(1); etat = T06_ABSENCE; tourner(1);
    panne = false;
    port = 0x00;                                     /* la carte a pu garder n'importe quoi */
    tourner(150);
    VERIFIE(VERT_ALLUME && !ROUGE_ALLUME && AUTRES_HAUTS, "après un échec : réécrit le bon état");

    /* ===== Forçage (console) ===== */
    T06F_Forcer(T06F_FORCE_ROUGE);
    tourner(1);
    VERIFIE(ROUGE_ALLUME && !VERT_ALLUME && T06F_LireMode() == T06F_FORCE_ROUGE, "forcé rouge");
    T06F_Forcer(T06F_FORCE_VERT);
    etat = T06_PRESENCE;
    tourner(1);
    VERIFIE(VERT_ALLUME && !ROUGE_ALLUME, "forcé vert malgré la présence");
    T06F_Forcer(T06F_FORCE_ETEINT);
    tourner(1);
    VERIFIE(!VERT_ALLUME && !ROUGE_ALLUME && AUTRES_HAUTS, "forcé éteint");
    T06F_Forcer((T06F_Mode)7);
    VERIFIE(T06F_LireMode() == T06F_FORCE_ETEINT, "mode invalide ignoré");
    T06F_Forcer(T06F_AUTO);
    tourner(1);
    VERIFIE(ROUGE_ALLUME && !VERT_ALLUME, "retour en automatique : rouge (présence)");

    /* ===== Contexte transmis tel quel ===== */
    T06F_Init(ecrire, NULL, maintenant);
    tourner(1);
    VERIFIE(T06F_ErreursEcriture() == 1u, "le contexte de l'init est passé à la fonction d'écriture");

    printf("%d/%d vérifications réussies\n", total - echecs, total);
    return echecs == 0 ? 0 : 1;
}
