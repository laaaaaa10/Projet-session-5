/* Faux ClickBoard_IO_MUX / TCA6416A pour les tests de t06_pcb04.c sur PC. */
#ifndef FAKE_CLICKBOARD_IO_MUX_H
#define FAKE_CLICKBOARD_IO_MUX_H
#include "stm32f4xx_hal.h"
#define TCA6416A_INPUT  1U
#define TCA6416A_OUTPUT 0U
typedef struct { I2C_HandleTypeDef *hi2c; } TCA6416A_HandleTypeDef;
typedef struct { TCA6416A_HandleTypeDef tca; uint8_t selected_channel; } ClickBoard_HandleTypeDef;
HAL_StatusTypeDef ClickBoard_InitPWM(ClickBoard_HandleTypeDef *dev, I2C_HandleTypeDef *hi2c);
HAL_StatusTypeDef ClickBoard_SelectChannel(ClickBoard_HandleTypeDef *dev, uint8_t channel);
HAL_StatusTypeDef ClickBoard_DisableMux(ClickBoard_HandleTypeDef *dev);
HAL_StatusTypeDef TCA6416A_PinMode(TCA6416A_HandleTypeDef *dev, uint8_t pin, uint8_t mode);
HAL_StatusTypeDef TCA6416A_ReadPort(TCA6416A_HandleTypeDef *dev, uint8_t port, uint8_t *value);
HAL_StatusTypeDef TCA6416A_WritePort(TCA6416A_HandleTypeDef *dev, uint8_t port, uint8_t value);
#endif
