/* Sedrick : execution des vrais HAL TIM/TIMEx/GPIO sur registres simules.
 * Verifie le routage PB1/TIM1 et l'independance de l'elevation TIM3.
 * Ce test ne mesure pas un signal physique. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include "porteuse_rampe.h"

uint32_t HAL_GetTick(void) { return 0; }

int main(void)
{
    void *registres = mmap((void *)0x40000000, 0x30000, PROT_READ | PROT_WRITE,
                           MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(registres != MAP_FAILED);
    memset(registres, 0, 0x30000);
    TIM3->PSC = 83; TIM3->ARR = 16665; TIM3->CCR3 = 8333;
    TIM5->PSC = 83; TIM5->ARR = 12499; TIM5->CCR3 = 6250;
    GPIOB->MODER = 0x55555555; GPIOB->AFR[0] = 0x22222222;
    TIM_TypeDef avant3 = *TIM3, avant5 = *TIM5;
    uint32_t modes = GPIOB->MODER, af = GPIOB->AFR[0];
    assert(PorteuseRampe_Init());
    assert(memcmp(&avant3, (const void *)TIM3, sizeof avant3) == 0);
    assert(memcmp(&avant5, (const void *)TIM5, sizeof avant5) == 0);
    assert((GPIOB->MODER & ~(3U << 2)) == (modes & ~(3U << 2)));
    assert((GPIOB->AFR[0] & ~(15U << 4)) == (af & ~(15U << 4)));
    assert(((GPIOB->MODER >> 2) & 3U) == 2U); /* PB1 alternate function */
    assert(((GPIOB->AFR[0] >> 4) & 15U) == GPIO_AF1_TIM1);
    TIM_HandleTypeDef *ir = PorteuseRampe_Timer();
    assert(ir->Instance == TIM1 && TIM1->PSC == 1U);
    assert(TIM1->ARR == 2210U && TIM1->CCR3 == 1105U);
    assert(((TIM1->CCMR2 >> 4) & 7U) == 6U); /* PWM1 canal 3 */
    /* Meme ordre que l'application : PWM_Start de William puis sortie N. */
    assert(HAL_TIM_PWM_Start(ir, PORTEUSE_RAMPE_CANAL) == HAL_OK);
    assert(PorteuseRampe_Demarrer());
    assert((TIM1->CCER & TIM_CCER_CC3NE) != 0U);
    assert((TIM1->BDTR & TIM_BDTR_MOE) != 0U);
    assert((TIM1->CR1 & TIM_CR1_CEN) != 0U);
    TIM_TypeDef reference_ir = *TIM1;

    TIM_HandleTypeDef moteur = {0};
    moteur.Instance = TIM3;
    moteur.Init.Prescaler = 83U;
    moteur.Init.Period = 3570U;
    moteur.Init.CounterMode = TIM_COUNTERMODE_UP;
    moteur.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    assert(HAL_TIM_PWM_Init(&moteur) == HAL_OK);
    TIM_OC_InitTypeDef oc = {0};
    oc.OCMode = TIM_OCMODE_PWM1;
    oc.OCPolarity = TIM_OCPOLARITY_HIGH;
    assert(HAL_TIM_PWM_ConfigChannel(&moteur, &oc, TIM_CHANNEL_3) == HAL_OK);
    const unsigned frequences[] = {60U, 80U, 800U};
    for (unsigned i = 0; i < sizeof frequences/sizeof frequences[0]; ++i) {
        uint32_t periode = 1000000U / frequences[i] - 1U;
        __HAL_TIM_SET_AUTORELOAD(&moteur, periode);
        __HAL_TIM_SET_COMPARE(&moteur, TIM_CHANNEL_3, (periode + 1U) / 2U);
        __HAL_TIM_SET_COUNTER(&moteur, 0);
        TIM3->EGR = TIM_EGR_UG;
        assert(HAL_TIM_PWM_Start_IT(&moteur, TIM_CHANNEL_3) == HAL_OK);
        assert(HAL_TIM_PWM_Stop_IT(&moteur, TIM_CHANNEL_3) == HAL_OK);
        assert(memcmp(&reference_ir, (const void *)TIM1, sizeof reference_ir) == 0);
    }
    puts("OK : PB1/TIM1_CH3N, 38 kHz, TIM3/TIM5 et autres broches preserves.");
    munmap(registres, 0x30000);
    return 0;
}
