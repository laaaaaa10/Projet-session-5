/* Vrais parking_high.c et parking_high_can.c, périphériques DOUBLES.
 * Adaptation et intégration : Sedrick Noiseux. Aucun essai sur STM32.
 * Monde idéal : niveaux espacés de 10000 pas, cible de 40 pas de large.
 * Sert au protocole et aux parcours ; ne valide ni force ni alignement réel. */
#include <assert.h>
#include <stdio.h>
#include "parking_high.h"
#include "parking_high_can.h"
#include "noeud.h"
#include "clickboard_io_mux.h"
#include "inductive_sensor.h"
#include "stepper_motor.h"
#include "drive_motor.h"

Stepper_HandleTypeDef stepper_height, stepper_rotation;
static uint32_t tick;
static double hauteur = 300, restants[2];
static double rotation_signee;
static int directions[2], arret_pas, arret_bras;
static bool rpi = true, boites_libres = true;
static TrameCan reponses[512];
static unsigned nb_reponses, nb_demarrages;
static uint8_t sequence;

uint32_t HAL_GetTick(void) { return tick; }
bool Noeud_RpiEnLigne(void) { return rpi; }
void Noeud_DefinirObservateur(Noeud_Observateur o) { (void)o; }
bool CanEsa_Envoyer(uint16_t id, const uint8_t *data, uint8_t dlc) {
    if (!boites_libres) return false;
    assert(nb_reponses < 512 && dlc <= 8);
    TrameCan *t = &reponses[nb_reponses++];
    t->id = id; t->dlc = dlc;
    for (unsigned n = 0; n < dlc; n++) t->data[n] = data[n];
    return true;
}
HAL_StatusTypeDef ClickBoard_InitPWM(ClickBoard_HandleTypeDef *d, I2C_HandleTypeDef *i) {
    (void)d; (void)i; return HAL_OK;
}
HAL_StatusTypeDef InductiveSensor_Init(InductiveSensor_HandleTypeDef *d, ClickBoard_HandleTypeDef *c) {
    d->clickboard = c; return HAL_OK;
}
HAL_StatusTypeDef InductiveSensor_Read(InductiveSensor_HandleTypeDef *d, uint8_t n, uint8_t *active) {
    (void)d; assert(n < 3);
    *active = hauteur >= n * 10000.0 - 20 && hauteur <= n * 10000.0 + 20;
    return HAL_OK;
}
HAL_StatusTypeDef DriveMotor_Init(void) { return HAL_OK; }
HAL_StatusTypeDef DriveMotor_Run(DriveMotorSens_t s, uint8_t duty) {
    (void)s; assert(duty == 80); nb_demarrages++;
    return arret_bras ? HAL_ERROR : HAL_OK;
}
HAL_StatusTypeDef DriveMotor_Stop(void) { return HAL_OK; }
void DriveMotor_EmergencyStop(uint8_t on) { arret_bras = on; }
HAL_StatusTypeDef Stepper_Run(Stepper_HandleTypeDef *d, StepperSens_t sens, uint32_t hz) {
    if (arret_pas) return HAL_ERROR;
    int axe = d == &stepper_rotation;
    directions[axe] = sens == STEPPER_ANTIHORAIRE ? 1 : -1;
    d->running = 1; d->move_active = 0; d->f_target = hz; nb_demarrages++;
    return HAL_OK;
}
HAL_StatusTypeDef Stepper_Move(Stepper_HandleTypeDef *d, StepperSens_t s, uint32_t pas, uint32_t hz) {
    HAL_StatusTypeDef r = Stepper_Run(d, s, hz);
    if (r == HAL_OK) { d->move_active = 1; restants[d == &stepper_rotation] = pas; }
    return r;
}
HAL_StatusTypeDef Stepper_MoveConstant(Stepper_HandleTypeDef *d, StepperSens_t s, uint32_t pas, uint32_t hz) {
    return Stepper_Move(d, s, pas, hz);
}
HAL_StatusTypeDef Stepper_Stop(Stepper_HandleTypeDef *d) { d->running = d->move_active = 0; return HAL_OK; }
void Stepper_Update(Stepper_HandleTypeDef *d) { (void)d; }
uint8_t Stepper_IsMoving(const Stepper_HandleTypeDef *d) { return d->running; }
void Stepper_EmergencyStop(uint8_t on) {
    arret_pas = on;
    if (on) { Stepper_Stop(&stepper_height); Stepper_Stop(&stepper_rotation); }
}

static void avancer(void) {
    Stepper_HandleTypeDef *axes[] = {&stepper_height, &stepper_rotation};
    for (unsigned i = 0; i < 2; i++) if (axes[i]->running) {
        double pas = axes[i]->f_target * .01;
        if (axes[i]->move_active) {
            if (pas > restants[i]) pas = restants[i];
            restants[i] -= pas;
            if (restants[i] < .0001) axes[i]->running = axes[i]->move_active = 0;
        }
        if (i == 0) hauteur += directions[i] * pas;
        else rotation_signee += directions[i] * pas;
    }
    tick += 10;
    ParkingHigh_Process();
    ParkingHighCan_Task();
}
static void finir(void) {
    uint32_t debut = tick;
    do { avancer(); assert(tick - debut < 180000); } while (ParkingHigh_IsBusy());
}
static uint8_t envoyer(uint16_t id, uint8_t action, uint8_t param) {
    TrameCan t = {.id=id, .dlc=(id == 0x050 ? 2 : 3), .data={++sequence, action, param}};
    ParkingHighCan_Frame(&t);
    return sequence;
}
static void etat(uint8_t niveau, uint8_t position, uint8_t bras, uint8_t reference) {
    uint8_t n, p, b, r;
    ParkingHigh_Read(&n, &p, &b, &r);
    assert(n == niveau && p == position && b == bras && r == reference);
    /* Sedrick Noiseux : un retour 0 doit annuler le déplacement signé de
     * l'aller, pas ajouter un second déplacement dans le même sens. */
    if (position == 0 && reference != 0)
        assert(rotation_signee > -.001 && rotation_signee < .001);
}
static void commande(uint16_t id, uint8_t action, uint8_t cible, uint8_t attendu) {
    unsigned debut = nb_reponses;
    uint8_t seq = envoyer(id, action, cible);
    assert(nb_reponses == debut + 1);
    assert(reponses[debut].id == id + 0x100 && reponses[debut].data[0] == seq);
    assert(reponses[debut].data[1] == RES_ACCEPTEE);
    finir();
    assert(nb_reponses == debut + 2);
    TrameCan *fin = &reponses[debut + 1];
    assert(fin->id == id + 0x100 && fin->data[0] == seq);
    assert(fin->data[1] == RES_TERMINEE && fin->data[2] == attendu && fin->data[3] == 0);
    if (id == 0x100) assert(fin->dlc == 5 && fin->data[4] == 2);
}
static void depot(uint8_t place) {
    uint8_t n = 1 + (place - 1) / 7, p = 1 + (place - 1) % 7;
    etat(0, 0, 1, 1);
    commande(0x120, 1, 0, 2);                   /* avant la barrière */
    unsigned avant = nb_demarrages;
    for (unsigned i = 0; i < 6000; i++) avancer(); /* attente humaine, aucun mouvement */
    assert(nb_demarrages == avant);
    commande(0x100, 3, 0, 0);                   /* véhicule confirmé, barrière refermée */
    commande(0x120, 2, 0, 1);
    commande(0x100, 1, n, n); commande(0x110, 1, p, p);
    commande(0x120, 1, 0, 2); commande(0x100, 4, 0, n);
    commande(0x120, 2, 0, 1); commande(0x110, 1, 0, 0); commande(0x100, 1, 0, 0);
    etat(0, 0, 1, 1);
}
static void retrait(uint8_t place) {
    uint8_t n = 1 + (place - 1) / 7, p = 1 + (place - 1) % 7;
    commande(0x100, 1, n, n); commande(0x110, 1, p, p);
    commande(0x120, 1, 0, 2); commande(0x100, 3, 0, n); commande(0x120, 2, 0, 1);
    commande(0x100, 1, 1, 1); commande(0x110, 1, 0, 0);
    commande(0x120, 1, 0, 2); commande(0x100, 4, 0, 1);
    commande(0x120, 2, 0, 1); commande(0x100, 1, 0, 0);
    etat(0, 0, 1, 1);
}

int main(void) {
    I2C_HandleTypeDef i2c = {0};
    assert(ParkingHigh_Init(&i2c) == HAL_OK);
    ParkingHighCan_Init();
    assert(ParkingHigh_Home() == 0);             /* appel de main.c au démarrage */
    assert(ParkingHigh_IsBusy()); finir(); etat(0, 0, 1, 1);
    unsigned avant = nb_demarrages;
    envoyer(0x050, 1, 0); avancer();
    assert(reponses[nb_reponses - 1].id == 0x051 && reponses[nb_reponses - 1].data[1] == 1);
    assert(nb_demarrages == avant);              /* 050 déjà référencé : aucun Home */
    rpi = false; avancer(); etat(0, 0, 1, 1);    /* perte Pi au repos : conserve référence */
    rpi = true; avancer();
    depot(1); depot(10); depot(14); retrait(10);
    puts("Home, 050 au repos, depots 1/10/14 et retrait 10 : OK");

    unsigned debut = nb_reponses;
    boites_libres = false;
    envoyer(0x120, 1, 0); finir();
    assert(nb_reponses == debut);
    boites_libres = true; avancer();
    assert(nb_reponses == debut + 2 && reponses[debut].data[1] == 1 && reponses[debut + 1].data[1] == 2);
    commande(0x120, 2, 0, 1);
    envoyer(0x120, 1, 0); avancer();
    rpi = false; avancer(); avancer();           /* perte Pi en mouvement : arrêt */
    assert(!ParkingHigh_IsBusy() && ParkingHigh_Result() == RES_INTERROMPUE);
    assert(ParkingHigh_GoToLevel(1) == CODE_NON_REFERENCE);
    bool arret = false, defaut = false;
    for (unsigned i = debut; i < nb_reponses; i++) {
        arret |= reponses[i].id == 0x001;
        defaut |= reponses[i].id == 0x010;
    }
    assert(arret && defaut);
    rpi = true; avancer(); envoyer(0x050, 1, 0); finir(); etat(0, 0, 1, 1);
    envoyer(0x110, 1, 7); avancer();             /* arrêt pendant rotation : angle perdu */
    TrameCan stop = {.id=0x004, .dlc=3, .data={1,6,0}};
    ParkingHighCan_Frame(&stop); avancer();
    assert(ParkingHigh_Home() == CODE_PLATEAU_PERDU);
    puts("Ordre ACK/fin, boites pleines, perte Pi en mouvement et angle perdu : OK");
    return 0;
}
