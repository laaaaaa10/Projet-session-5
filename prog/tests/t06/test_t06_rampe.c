/*
 * Tests sur PC du module T06 rampe (PCB-09, trames 0x310 / 0x311 / 0x302 / 0x080).
 * La ClickBoard PCB-04 et la PCB-09 sont simulées : canal du TMUX1308 et bit du port 0
 * réellement câblés, véhicule, parasite (autre source IR), erreurs I2C, et les capteurs
 * inductifs d'étage de Javier qui changent sur P0.5 à P0.7.
 * Compiler deux fois : -DT06R_PRESENCE_SI_PORTEUSE=1 (réflexion) et =0 (faisceau coupé).
 */
#include <stdio.h>
#include <string.h>
#include "t06_rampe.h"
#include "esa_can_ids.h"

/* ---- PCB-04 + PCB-09 simulées ---- */
typedef struct
{
    int8_t   emetteur;            /* canal du TMUX1308 choisi, -1 = aucun */
    uint8_t  canal_reel;          /* sortie S du TMUX1308 où IR_PWM est branché */
    uint8_t  bit_reel;            /* bit du port 0 où IR_OUT est branché */
    bool     vehicule;
    bool     parasite;            /* porteuse reçue même sans émetteur */
    bool     erreur;              /* échecs I2C */
    uint8_t  inductifs;           /* P0.5-P0.7 : capteurs d'étage (ne doivent rien changer) */
    uint32_t operations;          /* appels choisir + lire */
    uint32_t t_allume;            /* début de la rafale en cours */
    uint32_t plus_longue_rafale;  /* ms */
    uint32_t ms_allume;           /* temps total émetteur allumé (au bon canal) */
} Sim;

static Sim sim;
static uint32_t maintenant = 0;

static bool emetteur_utile(void) { return sim.emetteur == (int8_t)sim.canal_reel; }

static bool sim_choisir(void *ctx, int8_t canal)
{
    (void)ctx;
    sim.operations++;
    if (sim.erreur) return false;
    bool avant = emetteur_utile();
    sim.emetteur = canal;
    bool apres = emetteur_utile();
    if (!avant && apres) sim.t_allume = maintenant;
    if (avant && !apres)
    {
        uint32_t d = maintenant - sim.t_allume;
        if (d > sim.plus_longue_rafale) sim.plus_longue_rafale = d;
    }
    return true;
}
static bool sim_lire(void *ctx, uint8_t *niveaux)
{
    (void)ctx;
    sim.operations++;
    if (sim.erreur) return false;
    bool porteuse = sim.parasite;
    if (emetteur_utile())
    {
        /* Réflexion : la porteuse revient si un véhicule est là. Barrière : elle passe s'il n'y en a pas. */
        porteuse |= T06R_PRESENCE_SI_PORTEUSE ? sim.vehicule : !sim.vehicule;
    }
    uint8_t v = (uint8_t)(0x1Fu | (sim.inductifs & 0xE0u));     /* P0.0-P0.4 hautes (sans porteuse) */
    v |= (uint8_t)(1u << sim.bit_reel);
    if (porteuse) v &= (uint8_t)~(1u << sim.bit_reel);
    *niveaux = v;
    return true;
}
static const T06_Carte carte = { sim_choisir, sim_lire, &sim };

/* ---- Espion CAN ---- */
typedef struct { uint16_t id; uint8_t dlc; uint8_t d[8]; uint32_t t; } Trame;
#define MAX_TRAMES 2048
static Trame tr[MAX_TRAMES];
static int nb = 0;
static bool espion(uint16_t id, const uint8_t *data, uint8_t dlc)
{
    if (nb < MAX_TRAMES) { tr[nb].id = id; tr[nb].dlc = dlc; memcpy(tr[nb].d, data, dlc); tr[nb].t = maintenant; }
    nb++;
    return true;
}
static int compter(uint16_t id, int depuis) { int n = 0; for (int i = depuis; i < nb && i < MAX_TRAMES; i++) if (tr[i].id == id) n++; return n; }
static Trame *derniere(uint16_t id) { for (int i = (nb < MAX_TRAMES ? nb : MAX_TRAMES) - 1; i >= 0; i--) if (tr[i].id == id) return &tr[i]; return NULL; }

static uint32_t max_operations_par_appel = 0;
static void appel(void)
{
    uint32_t avant = sim.operations;
    T06R_Tache(maintenant);
    if (sim.operations - avant > max_operations_par_appel) max_operations_par_appel = sim.operations - avant;
}
/* Boucle principale : 2 appels par ms ; les capteurs d'étage changent sans arrêt */
static void une_ms(void)
{
    appel(); appel();
    if (emetteur_utile()) sim.ms_allume++;
    maintenant++;
    sim.inductifs = (uint8_t)((maintenant / 7u) << 5);
}
static void tourner(uint32_t duree_ms) { uint32_t fin = maintenant + duree_ms; while (maintenant < fin) une_ms(); }
/* Tourne jusqu'à une nouvelle trame id (ou délai max) ; retourne le délai écoulé, -1 si rien */
static int attendre_trame(uint16_t id, uint32_t max_ms)
{
    int avant = compter(id, 0);
    uint32_t t0 = maintenant;
    while (maintenant - t0 < max_ms)
    {
        une_ms();
        if (compter(id, 0) > avant) return (int)(maintenant - t0);
    }
    return -1;
}
static void recevoir(uint16_t id, uint8_t dlc, uint8_t d0) { uint8_t d[2] = { d0, 0 }; T06R_TraiterTrame(id, dlc, d); }

static int echecs = 0, total = 0;
#define VERIFIE(cond, msg) do { total++; if (!(cond)) { echecs++; printf("ECHEC : %s (ligne %d)\n", msg, __LINE__); } } while (0)

static bool trame_est(const Trame *t, uint16_t id, uint8_t a, uint8_t b, uint8_t c)
{
    return (t != NULL) && (t->id == id) && (t->dlc == 3u) && (t->d[0] == a) && (t->d[1] == b) && (t->d[2] == c);
}

int main(void)
{
    printf("Mode : présence = %s\n", T06R_PRESENCE_SI_PORTEUSE ? "porteuse reçue (réflexion)" : "faisceau coupé");

    /* ===== Avant l'init, et init refusée ===== */
    T06R_Tache(0);
    T06R_TraiterTrame(CAN_ID_IR_LECTURE_CMD, 1, (const uint8_t *)"\x02");
    VERIFIE(nb == 0, "rien avant T06R_Init");
    VERIFIE(!T06R_Init(NULL, espion, 0), "carte NULL refusée");
    T06_Carte incomplete = { sim_choisir, NULL, &sim };
    VERIFIE(!T06R_Init(&incomplete, espion, 0), "carte sans lire_recepteurs refusée");

    /* ===== Démarrage, rampe libre ===== */
    memset(&sim, 0, sizeof sim);
    sim.emetteur = 5;                                /* état quelconque avant l'init */
    sim.canal_reel = T06R_CANAL_EMETTEUR;
    sim.bit_reel = T06R_BIT_RECEPTEUR;
    VERIFIE(T06R_Init(&carte, espion, maintenant), "init");
    VERIFIE(sim.emetteur == -1, "émetteur éteint à l'init");
    VERIFIE(T06R_LireEtat() == T06_INCONNU && !T06R_EstValide(), "inconnu et non valide au départ");
    int dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 2000);
    VERIFIE(dt > 0 && dt <= 150, "1er 0x311 après validation, en 150 ms ou moins");
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 0, 0, 1), "1er 0x311 = [absence, 0, valide]");
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == 0, "aucun 0x310 au démarrage");
    VERIFIE(T06R_LireEtat() == T06_ABSENCE && T06R_EstValide(), "absence valide");

    /* ===== Présence puis absence (démonstration de la grille) ===== */
    sim.vehicule = true;
    dt = attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);
    VERIFIE(dt > 0 && dt <= 250, "présence confirmée en 250 ms ou moins");
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_CHANGEMENT), CAN_ID_IR_ENTREE_CHANGEMENT, 0, 1, 1), "0x310 = [0, présence, 1]");
    sim.vehicule = false;
    dt = attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);
    VERIFIE(dt > 0 && dt <= 250, "absence confirmée en 250 ms ou moins");
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_CHANGEMENT), CAN_ID_IR_ENTREE_CHANGEMENT, 0, 0, 2), "0x310 = [0, absence, 2]");

    /* ===== Pire délai sur 40 changements à des instants variés ===== */
    int pire = 0, rates = 0;
    for (int i = 0; i < 40; i++)
    {
        tourner(37u + (uint32_t)(i * 13) % 41u);     /* phase variée par rapport au cycle */
        sim.vehicule = !sim.vehicule;
        dt = attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);
        if (dt < 0) rates++;
        if (dt > pire) pire = dt;
    }
    printf("Pire délai de confirmation sur 40 changements : %d ms\n", pire);
    VERIFIE(rates == 0 && pire <= 250, "40 changements confirmés en 250 ms ou moins");
    VERIFIE(T06R_Compteur() == 42u, "compteur = 42 événements");

    /* ===== Impulsion courte filtrée ===== */
    tourner(200);
    int n310 = compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0);
    bool etat = sim.vehicule;
    sim.vehicule = !etat; tourner(40); sim.vehicule = etat;
    tourner(300);
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == n310, "impulsion de 40 ms ignorée");

    /* ===== Émetteur en rafales, accès I2C étalés ===== */
    printf("Plus longue rafale : %u ms, émetteur allumé %u %% du temps\n",
           (unsigned)sim.plus_longue_rafale, (unsigned)(sim.ms_allume * 100u / maintenant));
    VERIFIE(sim.plus_longue_rafale <= 5u, "émetteur allumé 5 ms au plus d'affilée");
    VERIFIE(sim.ms_allume * 100u / maintenant <= 25u, "émetteur allumé 25 % du temps au plus");
    VERIFIE(max_operations_par_appel <= 1u, "une seule opération I2C par appel");

    /* ===== Demandes : 0x302 et 0x080 ===== */
    if (sim.vehicule) { sim.vehicule = false; attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000); }
    tourner(100);
    int a311 = compter(CAN_ID_IR_ENTREE_COMPLET, 0), a310 = compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0);
    uint8_t c = T06R_Compteur();
    recevoir(CAN_ID_IR_LECTURE_CMD, 1, 2);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311 + 1, "0x302 [2] → 0x311");
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 0, c, 1), "0x311 = [absence, compteur, valide]");
    recevoir(CAN_ID_IR_LECTURE_CMD, 1, 0xFF);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311 + 2, "0x302 [FF] → 0x311");
    recevoir(CAN_ID_IR_LECTURE_CMD, 1, 1);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311 + 2, "0x302 [1] (BAS) ignorée");
    recevoir(CAN_ID_IR_LECTURE_CMD, 2, 2);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311 + 2, "0x302 de DLC 2 ignorée");
    recevoir(CAN_ID_SYNCHRO_CMD, 1, 0x01);
    recevoir(CAN_ID_SYNCHRO_CMD, 1, 0x03);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311 + 4, "0x080 [1] et [3] → 0x311");
    recevoir(CAN_ID_SYNCHRO_CMD, 1, 0x02);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311 + 4, "0x080 [2] (moteurs) ignorée");
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == a310 && T06R_Compteur() == c,
            "resynchronisation : aucun 0x310, compteur inchangé");
    sim.vehicule = true;
    attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);
    recevoir(CAN_ID_IR_LECTURE_CMD, 1, 2);
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 1, (uint8_t)(c + 1u), 1),
            "0x311 = [présence, compteur, valide]");
    sim.vehicule = false;
    attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);

    /* ===== Parasite : validité 0, aucun faux 0x310, puis retour ===== */
    tourner(100);
    a310 = compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0);
    sim.parasite = true;
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 1000);
    VERIFIE(dt > 0 && dt <= 120, "parasite → 0x311 en 120 ms ou moins");
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 0, T06R_Compteur(), 0), "0x311 = [absence, compteur, non fiable]");
    VERIFIE(T06R_Parasite() && !T06R_EstValide(), "parasite signalé");
    tourner(500);
    sim.parasite = false;
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 1000);
    VERIFIE(dt > 0 && dt <= 120, "fin du parasite → 0x311 valide en 120 ms ou moins");
    VERIFIE(derniere(CAN_ID_IR_ENTREE_COMPLET)->d[2] == 1u, "validité revenue");
    tourner(300);
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == a310, "aucun 0x310 causé par le parasite");

    /* Parasite de 30 ms : la validité ne bouge pas */
    a311 = compter(CAN_ID_IR_ENTREE_COMPLET, 0);
    sim.parasite = true; tourner(30); sim.parasite = false; tourner(300);
    VERIFIE(compter(CAN_ID_IR_ENTREE_COMPLET, 0) == a311, "parasite de 30 ms : aucun 0x311");

    /* ===== Erreurs I2C : validité 0 puis retour ===== */
    sim.erreur = true;
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 1000);
    VERIFIE(dt > 0 && dt <= 120, "erreurs I2C → 0x311 en 120 ms ou moins");
    VERIFIE(derniere(CAN_ID_IR_ENTREE_COMPLET)->d[2] == 0u, "erreurs I2C → non fiable");
    tourner(400);
    sim.erreur = false;
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 1000);
    VERIFIE(dt > 0 && dt <= 120 && derniere(CAN_ID_IR_ENTREE_COMPLET)->d[2] == 1u, "I2C rétabli → 0x311 valide");
    tourner(300);
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == a310, "aucun 0x310 causé par les erreurs I2C");
    VERIFIE(sim.emetteur == -1, "émetteur éteint entre les cycles");

    /* ===== 0x311 toutes les 60 s ===== */
    a311 = compter(CAN_ID_IR_ENTREE_COMPLET, 0);
    tourner(5u * 60000u + 100u);
    int periodiques = compter(CAN_ID_IR_ENTREE_COMPLET, 0) - a311;
    VERIFIE(periodiques == 5, "5 x 0x311 en 5 minutes");

    /* ===== Changement de câblage sur le banc (canal S2, bit P0.4) ===== */
    sim.canal_reel = 2u; sim.bit_reel = 4u;
    tourner(400);
    /* Mauvais câblage : la porteuse n'est jamais vue → état figé (réflexion : absence ; barrière : présence) */
    sim.vehicule = true; tourner(300); sim.vehicule = false; tourner(300);
    uint8_t c_avant = T06R_Compteur();
    a311 = compter(CAN_ID_IR_ENTREE_COMPLET, 0);
    VERIFIE(T06R_ChoisirCablage(2u, 4u, T06R_PRESENCE_SI_PORTEUSE != 0, maintenant), "nouveau câblage accepté");
    VERIFIE(!T06R_ChoisirCablage(8u, 4u, true, maintenant) && !T06R_ChoisirCablage(2u, 8u, true, maintenant), "canal ou bit > 7 refusé");
    uint8_t canal, bit; bool sens;
    T06R_LireCablage(&canal, &bit, &sens);
    VERIFIE(canal == 2u && bit == 4u && sens == (T06R_PRESENCE_SI_PORTEUSE != 0), "câblage relu");
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 2000);
    VERIFIE(dt > 0 && dt <= 150 && trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 0, c_avant, 1),
            "nouveau câblage : 0x311 valide, compteur conservé");
    sim.vehicule = true;
    dt = attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);
    VERIFIE(dt > 0 && trame_est(derniere(CAN_ID_IR_ENTREE_CHANGEMENT), CAN_ID_IR_ENTREE_CHANGEMENT, 0, 1, (uint8_t)(c_avant + 1u)),
            "nouveau câblage : présence détectée");
    sim.vehicule = false;
    attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000);

    /* ===== Compteur cyclique : 255 → 0 ===== */
    bool suite_ok = true;
    uint8_t precedent = T06R_Compteur();
    for (int i = 0; i < 300; i++)
    {
        tourner(30);
        sim.vehicule = !sim.vehicule;
        if (attendre_trame(CAN_ID_IR_ENTREE_CHANGEMENT, 1000) < 0) { suite_ok = false; break; }
        uint8_t v = derniere(CAN_ID_IR_ENTREE_CHANGEMENT)->d[2];
        if (v != (uint8_t)(precedent + 1u)) suite_ok = false;
        precedent = v;
    }
    VERIFIE(suite_ok, "compteur +1 à chaque 0x310, y compris de 255 à 0");

    /* ===== Redémarrage avec un véhicule déjà sur la rampe ===== */
    nb = 0;
    memset(&sim, 0, sizeof sim);
    sim.canal_reel = T06R_CANAL_EMETTEUR; sim.bit_reel = T06R_BIT_RECEPTEUR;
    sim.vehicule = true;
    T06R_Init(&carte, espion, maintenant);
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 2000);
    VERIFIE(dt > 0 && trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 1, 0, 1), "démarrage : 0x311 = [présence, 0, valide]");
    tourner(500);
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == 0, "démarrage avec véhicule : aucun 0x310");

    /* ===== Démarrage sans ClickBoard : 0x311 non fiable après 1 s, puis rétablissement ===== */
    nb = 0;
    memset(&sim, 0, sizeof sim);
    sim.canal_reel = T06R_CANAL_EMETTEUR; sim.bit_reel = T06R_BIT_RECEPTEUR;
    sim.erreur = true;
    T06R_Init(&carte, espion, maintenant);
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 3000);
    VERIFIE(dt >= (int)T06R_DELAI_MAX_VALIDATION_MS && dt <= (int)T06R_DELAI_MAX_VALIDATION_MS + 40,
            "sans carte : 1er 0x311 après 1 s");
    VERIFIE(trame_est(derniere(CAN_ID_IR_ENTREE_COMPLET), CAN_ID_IR_ENTREE_COMPLET, 0, 0, 0), "sans carte : [absence, 0, non fiable]");
    sim.erreur = false;
    dt = attendre_trame(CAN_ID_IR_ENTREE_COMPLET, 1000);
    VERIFIE(dt > 0 && derniere(CAN_ID_IR_ENTREE_COMPLET)->d[2] == 1u, "carte rétablie : 0x311 valide");
    VERIFIE(compter(CAN_ID_IR_ENTREE_CHANGEMENT, 0) == 0, "carte rétablie : aucun 0x310");

    /* ===== Aucune trame d'un autre identifiant ===== */
    bool autres = false;
    for (int i = 0; i < nb && i < MAX_TRAMES; i++)
        if (tr[i].id != CAN_ID_IR_ENTREE_CHANGEMENT && tr[i].id != CAN_ID_IR_ENTREE_COMPLET) autres = true;
    VERIFIE(!autres, "seulement 0x310 et 0x311");

    T06R_Stats s = T06R_LireStats();
    printf("Stats : %u cycles, %u erreurs, %u parasites, %u x 0x310, %u x 0x311\n",
           (unsigned)s.cycles, (unsigned)s.erreurs_carte, (unsigned)s.parasites,
           (unsigned)s.changements, (unsigned)s.complets);
    printf("%d/%d vérifications réussies\n", total - echecs, total);
    return echecs == 0 ? 0 : 1;
}
