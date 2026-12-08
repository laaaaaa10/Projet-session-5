/* Integration et correction : Sedrick Noiseux, 2026-12-08.
 * Scan materiel : MB1, S0 -> P0.3, faisceau, 100/0/100 %.
 * PB1 = TIM1_CH3N en AF1 (STM32F407, DS8626 table 9).
 * TIM3 reste exclusivement disponible pour l'elevation PB0 / CH3.
 * La porteuse est autonome ; le pilote PCB-04 de William commute le MUX.
 */
#include "porteuse_rampe.h"

static TIM_HandleTypeDef s_tim;

bool PorteuseRampe_Init(void)
{
    TIM_OC_InitTypeDef oc = {0};
    TIM_BreakDeadTimeConfigTypeDef protection = {0};
    GPIO_InitTypeDef gpio = {0};

    __HAL_RCC_TIM1_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    s_tim.Instance = TIM1;
    /* Horloge APB2 timers = 168 MHz dans SystemClock_Config de ce projet.
     * 168 MHz / 2 / 2211 = 37991,86 Hz ; rapport cyclique voisin de 50 %. */
    s_tim.Init.Prescaler = 1U;
    s_tim.Init.CounterMode = TIM_COUNTERMODE_UP;
    s_tim.Init.Period = 2210U;
    s_tim.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    s_tim.Init.RepetitionCounter = 0U;
    s_tim.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    if (HAL_TIM_PWM_Init(&s_tim) != HAL_OK) return false;

    oc.OCMode = TIM_OCMODE_PWM1;
    oc.Pulse = 1105U;
    oc.OCPolarity = TIM_OCPOLARITY_HIGH;
    oc.OCNPolarity = TIM_OCNPOLARITY_HIGH;
    oc.OCFastMode = TIM_OCFAST_DISABLE;
    oc.OCIdleState = TIM_OCIDLESTATE_RESET;
    oc.OCNIdleState = TIM_OCNIDLESTATE_RESET;
    if (HAL_TIM_PWM_ConfigChannel(&s_tim, &oc, PORTEUSE_RAMPE_CANAL) != HAL_OK) return false;

    protection.OffStateRunMode = TIM_OSSR_DISABLE;
    protection.OffStateIDLEMode = TIM_OSSI_DISABLE;
    protection.LockLevel = TIM_LOCKLEVEL_OFF;
    protection.DeadTime = 0U;
    protection.BreakState = TIM_BREAK_DISABLE;
    protection.BreakPolarity = TIM_BREAKPOLARITY_HIGH;
    protection.AutomaticOutput = TIM_AUTOMATICOUTPUT_DISABLE;
    if (HAL_TIMEx_ConfigBreakDeadTime(&s_tim, &protection) != HAL_OK) return false;

    /* Execute apres MX_TIM3_Init : remplace son AF2 sur PB1 uniquement.
     * PB0 (STEP elevation) et PB7 (DIR rotation) restent inchanges. */
    gpio.Pin = GPIO_PIN_1;
    gpio.Mode = GPIO_MODE_AF_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    gpio.Alternate = GPIO_AF1_TIM1;
    HAL_GPIO_Init(GPIOB, &gpio);
    return true;
}

TIM_HandleTypeDef *PorteuseRampe_Timer(void)
{
    return &s_tim;
}

bool PorteuseRampe_Demarrer(void)
{
    /* PWM_Start du pilote T06 active CH3 ; PB1 necessite en plus CH3N.
     * Aucun GPIO n'est affecte a la sortie CH3 principale.
     * Aucune interruption, aucun timer moteur, aucune temporisation bloquante. */
    return HAL_TIMEx_PWMN_Start(&s_tim, PORTEUSE_RAMPE_CANAL) == HAL_OK;
}
