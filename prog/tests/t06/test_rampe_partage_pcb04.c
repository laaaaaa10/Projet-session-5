/* Integration hote de Sedrick Noiseux, 2026-12-08.
 * Les vrais pilotes TCA/ClickBoard et ParkingHigh_Init sont executes.
 * Seuls HAL, le moteur DC et les niveaux electriques sont simules.
 * Ce test ne valide ni le cablage ni la carte reelle.
 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "t06_pcb04.h"
#include "t06_rampe.h"
#include "t06_feu.h"
#include "parking_high.h"

I2C_TypeDef fake_i2c1, fake_i2c3;
GPIO_TypeDef fake_gpioa, fake_gpiob, fake_gpioc;
static uint32_t tick;
static uint8_t regs[8];
static bool voiture;
static uint8_t bit_physique = 3;
static bool panne_entrees;
static unsigned changements, complets;
static uint32_t dates[100];
static uint8_t validites[100];

HAL_StatusTypeDef HAL_I2C_DeInit(I2C_HandleTypeDef *h) { (void)h; return HAL_OK; }
HAL_StatusTypeDef HAL_I2C_Init(I2C_HandleTypeDef *h) { (void)h; return HAL_OK; }
void HAL_GPIO_Init(GPIO_TypeDef *p, GPIO_InitTypeDef *i) { (void)p; (void)i; }
void HAL_GPIO_WritePin(GPIO_TypeDef *p, uint16_t b, GPIO_PinState s) { (void)p; (void)b; (void)s; }
GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *p, uint16_t b) { (void)p; (void)b; return GPIO_PIN_SET; }
void HAL_Delay(uint32_t ms) { tick += ms; }
uint32_t HAL_GetTick(void) { return tick; }
HAL_StatusTypeDef HAL_TIM_PWM_Start(TIM_HandleTypeDef *h, uint32_t c) { (void)h; assert(c == TIM_CHANNEL_2); return HAL_OK; }
HAL_StatusTypeDef DriveMotor_Init(void) { return HAL_OK; }

HAL_StatusTypeDef HAL_I2C_IsDeviceReady(I2C_HandleTypeDef *h, uint16_t a, uint32_t n, uint32_t t)
{ (void)n; (void)t; assert(h->Instance == I2C1 && a == (0x20 << 1)); return HAL_OK; }

HAL_StatusTypeDef HAL_I2C_Mem_Read(I2C_HandleTypeDef *h, uint16_t a, uint16_t r, uint16_t sz, uint8_t *v, uint16_t n, uint32_t t)
{
    (void)t; assert(h->Instance == I2C1 && a == (0x20 << 1));
    assert(r < 8 && sz == I2C_MEMADD_SIZE_8BIT && n == 1);
    if (r == 0 && panne_entrees) return HAL_ERROR;
    if (r == 0) {
        uint8_t niveaux = 0xFF;
        if (regs[3] == 0 && !voiture) niveaux &= (uint8_t)~(1u << bit_physique);
        *v = ((niveaux & regs[6]) | (regs[2] & (uint8_t)~regs[6])) ^ regs[4];
    } else *v = regs[r];
    return HAL_OK;
}

HAL_StatusTypeDef HAL_I2C_Mem_Write(I2C_HandleTypeDef *h, uint16_t a, uint16_t r, uint16_t sz, uint8_t *v, uint16_t n, uint32_t t)
{
    (void)t; assert(h->Instance == I2C1 && a == (0x20 << 1));
    assert(r >= 2 && r < 8 && sz == I2C_MEMADD_SIZE_8BIT && n == 1);
    regs[r] = *v;
    return HAL_OK;
}

static bool envoyer(uint16_t id, const uint8_t *d, uint8_t len)
{
    assert(len == 3);
    if (id == 0x310) changements++;
    else {
        assert(id == 0x311 && complets < 100);
        dates[complets] = tick; validites[complets++] = d[2];
    }
    return true;
}

static void avancer(unsigned duree)
{
    uint32_t fin = tick + duree;
    for (; tick < fin; tick++) {
        T06R_Tache(tick);
        T06F_Tache(tick);
    }
}

int main(void)
{
    I2C_HandleTypeDef bus = { I2C1 };
    TIM_HandleTypeDef pwm = {0};
    T06_Pcb04 pcb;
    memset(regs, 0xFF, sizeof regs); regs[4] = regs[5] = 0;
    assert(T06_Pcb04_Init(&pcb, &bus, &pwm, TIM_CHANNEL_2));
    T06_Carte interface = T06_Pcb04_Interface(&pcb);
    assert(T06_Pcb04_DefinirSorties(&pcb, T06F_MASQUE_SORTIES, T06F_NIVEAUX_ETEINTS));
    assert(ParkingHigh_Init(&bus) == HAL_OK);
    assert(regs[6] == 0xF9); /* seuls P0.1/2 en sortie, P0.3 et P0.5..7 en entree */
    assert(regs[7] == 0xF0 && regs[3] == 8);
    assert(T06R_Init(&interface, envoyer, tick));
    assert(T06F_Init(T06_Pcb04_EcrireSorties, &pcb, tick));
    avancer(2000);
    assert(T06R_EstValide() && T06R_LireEtat() == T06_ABSENCE);
    assert(complets == 1 && changements == 0 && regs[2] == 0xFD);
    voiture = true; avancer(2000);
    assert(T06R_EstValide() && T06R_LireEtat() == T06_PRESENCE);
    assert(changements == 1 && regs[2] == 0xFB);
    voiture = false; avancer(2000);
    assert(T06R_EstValide() && T06R_LireEtat() == T06_ABSENCE);
    assert(changements == 2 && T06R_LireStats().erreurs_carte == 0);
    puts("OK : partage PCB04 + ParkingHigh_Init, detection stable et deux transitions.");

    /* Une panne reste un defaut ; les DEL ne doivent pas fabriquer une presence. */
    panne_entrees = true; avancer(300);
    assert(!T06R_EstValide());
    assert(T06F_LireAffichage() == T06F_ROUGE_CLIGNOTANT);
    unsigned rouge = 0, eteint = 0;
    for (unsigned i = 0; i < 1200; i++) {
        avancer(1);
        assert(regs[2] == 0xFB || regs[2] == 0xFF);
        if (regs[2] == 0xFB) rouge++; else eteint++;
    }
    assert(rouge > 0 && eteint > 0);
    panne_entrees = false; avancer(1200);
    assert(T06R_EstValide() && T06R_LireEtat() == T06_ABSENCE);
    assert(regs[2] == 0xFD && changements == 2);
    assert(regs[6] == 0xF9); /* entrees d'etage conservees apres recuperation */
    puts("OK : panne I2C, feu rouge clignotant, retour fiable sans faux passage.");
    return 0;
}
