/* Double HAL pour exécution hôte du vrai parking_high.c, aucun matériel.
 * Adaptation et intégration : Sedrick Noiseux. */
#ifndef FAKE_HAL_H
#define FAKE_HAL_H
#include <stdint.h>
typedef enum { HAL_OK, HAL_ERROR, HAL_BUSY, HAL_TIMEOUT } HAL_StatusTypeDef;
typedef enum { GPIO_PIN_RESET, GPIO_PIN_SET } GPIO_PinState;
typedef struct { int unused; } I2C_HandleTypeDef;
typedef struct { int unused; } CAN_HandleTypeDef;
typedef struct { int unused; } TIM_HandleTypeDef;
typedef struct { int unused; } GPIO_TypeDef;
uint32_t HAL_GetTick(void);
#endif
