/* Faux HAL minimal pour compiler t06_pcb04.c sur PC (tests T06). */
#ifndef FAKE_STM32F4XX_HAL_H
#define FAKE_STM32F4XX_HAL_H
#include <stdint.h>
#include <stddef.h>

typedef enum { HAL_OK = 0, HAL_ERROR = 1, HAL_BUSY = 2, HAL_TIMEOUT = 3 } HAL_StatusTypeDef;
typedef struct { int n; } I2C_TypeDef;
typedef struct { int n; } GPIO_TypeDef;
extern I2C_TypeDef  fake_i2c1, fake_i2c3;
extern GPIO_TypeDef fake_gpioa, fake_gpiob, fake_gpioc;
#define I2C1  (&fake_i2c1)
#define I2C3  (&fake_i2c3)
#define GPIOA (&fake_gpioa)
#define GPIOB (&fake_gpiob)
#define GPIOC (&fake_gpioc)
typedef struct { I2C_TypeDef *Instance; } I2C_HandleTypeDef;
typedef struct { int n; } TIM_HandleTypeDef;
typedef struct { int n; } CAN_HandleTypeDef;
#define TIM_CHANNEL_2 0x4u
#define TIM_CHANNEL_4 0xCu
typedef enum { GPIO_PIN_RESET = 0, GPIO_PIN_SET } GPIO_PinState;
typedef struct { uint32_t Pin, Mode, Pull, Speed, Alternate; } GPIO_InitTypeDef;
#define GPIO_PIN_6 0x0040u
#define GPIO_PIN_8 0x0100u
#define GPIO_PIN_9 0x0200u
#define GPIO_MODE_OUTPUT_OD 0x11u
#define GPIO_NOPULL 0u
#define GPIO_SPEED_FREQ_LOW 0u
#define __HAL_RCC_GPIOA_CLK_ENABLE() do {} while (0)
#define __HAL_RCC_GPIOB_CLK_ENABLE() do {} while (0)
#define __HAL_RCC_GPIOC_CLK_ENABLE() do {} while (0)
#define __HAL_RCC_I2C1_FORCE_RESET()   do {} while (0)
#define __HAL_RCC_I2C1_RELEASE_RESET() do {} while (0)
#define __HAL_RCC_I2C3_FORCE_RESET()   do {} while (0)
#define __HAL_RCC_I2C3_RELEASE_RESET() do {} while (0)

HAL_StatusTypeDef HAL_I2C_DeInit(I2C_HandleTypeDef *h);
HAL_StatusTypeDef HAL_I2C_Init(I2C_HandleTypeDef *h);
void HAL_GPIO_Init(GPIO_TypeDef *p, GPIO_InitTypeDef *i);
void HAL_GPIO_WritePin(GPIO_TypeDef *p, uint16_t b, GPIO_PinState s);
GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *p, uint16_t b);
void HAL_Delay(uint32_t ms);
uint32_t HAL_GetTick(void);
HAL_StatusTypeDef HAL_TIM_PWM_Start(TIM_HandleTypeDef *h, uint32_t canal);
#define I2C_MEMADD_SIZE_8BIT 1u
HAL_StatusTypeDef HAL_I2C_IsDeviceReady(I2C_HandleTypeDef *, uint16_t, uint32_t, uint32_t);
HAL_StatusTypeDef HAL_I2C_Mem_Read(I2C_HandleTypeDef *, uint16_t, uint16_t, uint16_t, uint8_t *, uint16_t, uint32_t);
HAL_StatusTypeDef HAL_I2C_Mem_Write(I2C_HandleTypeDef *, uint16_t, uint16_t, uint16_t, uint8_t *, uint16_t, uint32_t);
#endif
