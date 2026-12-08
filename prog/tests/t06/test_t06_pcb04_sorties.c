/*
 * Tests sur PC des sorties du port 0 de t06_pcb04.c (feu de la rampe sur le HAUT).
 * Le TCA6416A est simulé (registres de configuration et de sortie du port 0, pannes I2C)
 * avec le faux HAL de fake_pcb04/.
 */
#include <stdio.h>
#include <stdbool.h>
#include "t06_pcb04.h"

/* ---- Faux HAL ---- */
I2C_TypeDef  fake_i2c1, fake_i2c3;
GPIO_TypeDef fake_gpioa, fake_gpiob, fake_gpioc;
static uint32_t tick = 0;
HAL_StatusTypeDef HAL_I2C_DeInit(I2C_HandleTypeDef *h) { (void)h; return HAL_OK; }
HAL_StatusTypeDef HAL_I2C_Init(I2C_HandleTypeDef *h) { (void)h; return HAL_OK; }
void HAL_GPIO_Init(GPIO_TypeDef *p, GPIO_InitTypeDef *i) { (void)p; (void)i; }
void HAL_GPIO_WritePin(GPIO_TypeDef *p, uint16_t b, GPIO_PinState s) { (void)p; (void)b; (void)s; }
GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *p, uint16_t b) { (void)p; (void)b; return GPIO_PIN_SET; }
void HAL_Delay(uint32_t ms) { tick += ms; }
uint32_t HAL_GetTick(void) { return tick; }
HAL_StatusTypeDef HAL_TIM_PWM_Start(TIM_HandleTypeDef *h, uint32_t c) { (void)h; (void)c; return HAL_OK; }

/* ---- Faux TCA6416A (port 0) ---- */
static uint8_t cfg0 = 0xFF, out0 = 0xFF, entrees = 0xF7;   /* entrees : niveaux externes */
static bool panne = false;
static int  passages_a_zero[8];                            /* sortie activée alors que son niveau est 0 (DEL allumée) */
static void mise_sous_tension(void) { cfg0 = 0xFF; out0 = 0xFF; }

HAL_StatusTypeDef ClickBoard_InitPWM(ClickBoard_HandleTypeDef *d, I2C_HandleTypeDef *h)
{ d->tca.hi2c = h; return panne ? HAL_ERROR : HAL_OK; }
HAL_StatusTypeDef ClickBoard_SelectChannel(ClickBoard_HandleTypeDef *d, uint8_t c)
{ (void)d; (void)c; return panne ? HAL_ERROR : HAL_OK; }
HAL_StatusTypeDef ClickBoard_DisableMux(ClickBoard_HandleTypeDef *d)
{ (void)d; return panne ? HAL_ERROR : HAL_OK; }
HAL_StatusTypeDef TCA6416A_PinMode(TCA6416A_HandleTypeDef *d, uint8_t pin, uint8_t mode)
{
    (void)d;
    if (panne || pin >= 8) return HAL_ERROR;
    if (mode == TCA6416A_OUTPUT)
    {
        if (((out0 >> pin) & 1u) == 0u) passages_a_zero[pin]++;
        cfg0 &= (uint8_t)~(1u << pin);
    }
    else cfg0 |= (uint8_t)(1u << pin);
    return HAL_OK;
}
HAL_StatusTypeDef TCA6416A_ReadPort(TCA6416A_HandleTypeDef *d, uint8_t port, uint8_t *v)
{
    (void)d;
    if (panne || port != 0) return HAL_ERROR;
    *v = (uint8_t)((entrees & cfg0) | (out0 & (uint8_t)~cfg0));   /* une sortie se relit à son niveau */
    return HAL_OK;
}
HAL_StatusTypeDef TCA6416A_WritePort(TCA6416A_HandleTypeDef *d, uint8_t port, uint8_t v)
{
    (void)d;
    if (panne || port != 0) return HAL_ERROR;
    out0 = v;
    return HAL_OK;
}

static int echecs = 0, total = 0;
#define VERIFIE(cond, msg) do { total++; if (!(cond)) { echecs++; printf("ECHEC : %s (ligne %d)\n", msg, __LINE__); } } while (0)

int main(void)
{
    I2C_HandleTypeDef hi2c1 = { I2C1 };
    TIM_HandleTypeDef htim2 = { 0 };
    T06_Pcb04 carte;

    /* ===== BAS : aucune sortie, le port 0 reste en entrées ===== */
    cfg0 = 0x00;                                        /* état quelconque avant l'init */
    VERIFIE(T06_Pcb04_Init(&carte, &hi2c1, &htim2, TIM_CHANNEL_2), "init");
    VERIFIE(cfg0 == 0xFF && carte.sorties_p0 == 0u, "sans sorties : P0.0-P0.7 en entrées");

    /* ===== HAUT : feu sur P0.1 et P0.2 ===== */
    mise_sous_tension();
    VERIFIE(T06_Pcb04_Init(&carte, &hi2c1, &htim2, TIM_CHANNEL_2), "init (HAUT)");
    VERIFIE(T06_Pcb04_DefinirSorties(&carte, 0x06, 0xFF), "sorties définies");
    VERIFIE(cfg0 == 0xF9, "P0.1 et P0.2 en sorties, les autres en entrées");
    VERIFIE(passages_a_zero[1] == 0 && passages_a_zero[2] == 0, "aucune DEL allumée en passant en sortie");
    VERIFIE(T06_Pcb04_EcrireSorties(&carte, 0xFB) && out0 == 0xFB, "rouge allumé (P0.2 = 0)");
    T06_Carte itf = T06_Pcb04_Interface(&carte);
    uint8_t lu = 0;
    VERIFIE(itf.lire_recepteurs(itf.ctx, &lu) && ((lu >> 3) & 1u) == 0u, "récepteur P0.3 toujours lu");
    VERIFIE(((lu >> 2) & 1u) == 0u && ((lu >> 1) & 1u) == 1u, "les sorties se relisent à leur niveau");

    /* ===== Panne et remise sous tension du TCA6416A : le feu est réappliqué ===== */
    panne = true;
    for (int i = 0; i < 3; i++) itf.lire_recepteurs(itf.ctx, &lu);
    VERIFIE(!carte.pret, "3 erreurs I2C : carte à réinitialiser");
    VERIFIE(!T06_Pcb04_EcrireSorties(&carte, 0xFD), "écriture refusée pendant la panne");
    mise_sous_tension();                                /* le TCA6416A a perdu ses registres */
    panne = false;
    tick += 1000u;                                      /* une reprise au plus par seconde */
    VERIFIE(T06_Pcb04_EcrireSorties(&carte, 0xFD), "écriture après la panne");
    VERIFIE(carte.pret && carte.reprises == 1u, "carte reprise");
    VERIFIE(cfg0 == 0xF9 && out0 == 0xFD, "reprise : sorties remises et dernier niveau (vert) réappliqué");
    VERIFIE(passages_a_zero[2] == 0, "reprise : aucune impulsion sur le rouge (éteint voulu)");
    VERIFIE(passages_a_zero[1] == 1, "reprise : le vert repasse en sortie directement allumé");

    /* ===== Carte absente au démarrage : sorties appliquées à la première reprise ===== */
    panne = true;
    mise_sous_tension();
    VERIFIE(!T06_Pcb04_Init(&carte, &hi2c1, &htim2, TIM_CHANNEL_2), "init sans carte");
    VERIFIE(!T06_Pcb04_DefinirSorties(&carte, 0x06, 0xFF), "sorties retenues, pas appliquées");
    panne = false;
    tick += 1000u;
    VERIFIE(T06_Pcb04_EcrireSorties(&carte, 0xFF) && cfg0 == 0xF9 && out0 == 0xFF, "carte arrivée : feu configuré, éteint");

    VERIFIE(!T06_Pcb04_EcrireSorties(NULL, 0xFF) && !T06_Pcb04_DefinirSorties(NULL, 0x06, 0xFF), "pointeur nul refusé");

    printf("%d/%d vérifications réussies\n", total - echecs, total);
    return echecs == 0 ? 0 : 1;
}
