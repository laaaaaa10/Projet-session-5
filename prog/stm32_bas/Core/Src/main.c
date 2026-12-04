/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.c
  * @brief          : Main program body
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */
/* Includes ------------------------------------------------------------------*/
#include "main.h"
#include "can.h"
#include "dma.h"
#include "i2c.h"
#include "spi.h"
#include "tim.h"
#include "usart.h"
#include "usb_device.h"
#include "gpio.h"

/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */
#include "console.h"     /* console USB (micro-USB) + USART2 */
#include "esa_can.h"     /* service CAN */
#include "noeud.h"       /* heartbeat, surveillance du RPi, aiguillage des trames */
#include "t07_del.h"     /* T07 : DEL de places et eclairage */
#include "essai_t07.h"   /* essai de T07 par la console */
#include "essai_del.h"   /* balayage des DEL une a une (releve des positions) */
#include "t06_ir.h"      /* T06 : detection IR des places */
#include "t06_pcb04.h"   /* T06 : ClickBoard PCB-04 (pilote de l'enseignant) */
#include "essai_t06.h"   /* essai de T06 par la console */
#include "t06_rampe.h"   /* T06 : detecteur IR de la rampe (HAUT, PCB-09) */
#include "t06_feu.h"     /* T06 : feu vert / rouge de la rampe (HAUT, PCB-09) */
#include "essai_rampe.h" /* essai de la rampe par la console (HAUT) */
#include "esa_noeud.h"   /* ESA_NOEUD : BAS, HAUT ou BORNE (esa_noeud.h) */
/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/
/* USER CODE BEGIN PTD */

/* USER CODE END PTD */

/* Private define ------------------------------------------------------------*/
/* USER CODE BEGIN PD */
/* 1 = CAN en boucle interne : Discovery seule, sans transceiver ni autre noeud
 * 0 = vrai bus CAN (plusieurs STM32 relies par le bornier CAN du PCB-12) */
#define ESSAI_CAN_LOOPBACK   1
/* 1 = sur le vrai bus, ce STM32 joue aussi le faux RPi (demo, hb, ecl...) : il traite
 *     ses propres trames (echo local). Un seul noeud du bus le fait : le BAS. */
#define ESSAI_FAUX_RPI       (ESA_NOEUD == ESA_NOEUD_BAS)
/* 1 = balayage des DEL une a une (essai_del) au lieu de l'application T07 */
#define ESSAI_BALAYAGE_DEL   0
/* 1 = essai sur le banc : le BAS allume aussi l'eclairage du niveau 0 (DEL du dessous de
 *     sa PCB-03) pour demontrer ecl. Mettre 0 pour la maquette (le BAS n'a pas d'eclairage). */
#define ESSAI_ECLAIRAGE_BANC 1
/* Cartes PCB-04 branchees pour T06 : 1 = MikroBus 1 seulement, 2 = MikroBus 1 et 2 */
#define ESSAI_NB_CARTES_IR   2
/* HAUT : 1 = detecteur IR et feu de la rampe (PCB-09 sur une PCB-04). Maquette : MikroBus 2
 * (I2C1, PWM TIM2 CH2 / PA1). Essai : si rien sur le MikroBus 2, le MikroBus 1 est essaye
 * (I2C3, PWM TIM3 CH4 / PB1) ; la commande « rampe » dit lequel est utilise. */
#define ESSAI_RAMPE          1
/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/
/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/

/* USER CODE BEGIN PV */
#if (ESA_NOEUD == ESA_NOEUD_BAS)
static T06_Pcb04 s_ir_pcb04[T06_NB_CARTES_MAX];   /* ClickBoard PCB-04 de T06 */
static T06_Carte s_ir_cartes[T06_NB_CARTES_MAX];
#endif
#if (ESA_NOEUD == ESA_NOEUD_HAUT) && ESSAI_RAMPE
static T06_Pcb04 s_rampe_pcb04;                    /* ClickBoard du MikroBus 2 (rampe) */
static T06_Carte s_rampe_carte;
#endif

/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/
void SystemClock_Config(void);
/* USER CODE BEGIN PFP */

/* USER CODE END PFP */

/* Private user code ---------------------------------------------------------*/
/* USER CODE BEGIN 0 */

/* USER CODE END 0 */

/**
  * @brief  The application entry point.
  * @retval int
  */
int main(void)
{

  /* USER CODE BEGIN 1 */

  /* USER CODE END 1 */

  /* MCU Configuration--------------------------------------------------------*/

  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */
  HAL_Init();

  /* USER CODE BEGIN Init */

  /* USER CODE END Init */

  /* Configure the system clock */
  SystemClock_Config();

  /* USER CODE BEGIN SysInit */

  /* USER CODE END SysInit */

  /* Initialize all configured peripherals */
  MX_GPIO_Init();
  MX_DMA_Init();
  MX_CAN1_Init();
  MX_SPI1_Init();
  MX_I2C1_Init();
  MX_I2C3_Init();
  MX_TIM2_Init();
  MX_TIM3_Init();
  MX_USART2_UART_Init();
  MX_USB_DEVICE_Init();
  /* USER CODE BEGIN 2 */
  Console_Init();
#if ESSAI_BALAYAGE_DEL
  EssaiDel_Init();
#else
  if (!CanEsa_Init(&hcan1, ESSAI_CAN_LOOPBACK))
  {
    Console_Ecrire("ERREUR : CanEsa_Init\r\n");
  }
  CanEsa_ActiverEchoLocal(ESSAI_FAUX_RPI);
#if (ESA_NOEUD == ESA_NOEUD_BAS) && ESSAI_ECLAIRAGE_BANC
  if (!T07_Init(&T07_CONFIG_BAS_BANC, &hspi1, CanEsa_Envoyer))
#else
  if (!T07_Init(T07_ConfigDuNoeud(), &hspi1, CanEsa_Envoyer))
#endif
  {
    Console_Ecrire("ERREUR : T07_Init\r\n");
  }
#if (ESA_NOEUD == ESA_NOEUD_BAS)
  /* T06 : PCB-04 sur MikroBus 1 (I2C3, PWM TIM3 CH4 / PB1) et MikroBus 2 (I2C1, PWM TIM2 CH2 / PA1) */
  if (!T06_Pcb04_Init(&s_ir_pcb04[0], &hi2c3, &htim3, TIM_CHANNEL_4))
  {
    Console_Ecrire("ERREUR : PCB-04 du MikroBus 1 (I2C3, adresse 0x20)\r\n");
  }
  s_ir_cartes[0] = T06_Pcb04_Interface(&s_ir_pcb04[0]);
#if (ESSAI_NB_CARTES_IR >= 2)
  if (!T06_Pcb04_Init(&s_ir_pcb04[1], &hi2c1, &htim2, TIM_CHANNEL_2))
  {
    Console_Ecrire("ERREUR : PCB-04 du MikroBus 2 (I2C1, adresse 0x20)\r\n");
  }
  s_ir_cartes[1] = T06_Pcb04_Interface(&s_ir_pcb04[1]);
#endif
  if (!T06_Init(s_ir_cartes, ESSAI_NB_CARTES_IR, CanEsa_Envoyer, HAL_GetTick()))
  {
    Console_Ecrire("ERREUR : T06_Init\r\n");
  }
#endif
#if (ESA_NOEUD == ESA_NOEUD_HAUT) && ESSAI_RAMPE
  /* T06 rampe : PCB-09 sur une PCB-04 ; MikroBus 2 d'abord (maquette), sinon MikroBus 1 (banc) */
  if (T06_Pcb04_Init(&s_rampe_pcb04, &hi2c1, &htim2, TIM_CHANNEL_2))
  {
    EssaiRampe_DefinirMikroBus(2u);
  }
  else if (T06_Pcb04_Init(&s_rampe_pcb04, &hi2c3, &htim3, TIM_CHANNEL_4))
  {
    EssaiRampe_DefinirMikroBus(1u);
  }
  else
  {
    (void)T06_Pcb04_Init(&s_rampe_pcb04, &hi2c1, &htim2, TIM_CHANNEL_2);   /* reprises sur le MikroBus 2 */
    EssaiRampe_DefinirMikroBus(0u);
    Console_Ecrire("ERREUR : aucune PCB-04 (adresse 0x20) sur le MikroBus 2 ni 1 : rampe non fiable\r\n");
  }
  s_rampe_carte = T06_Pcb04_Interface(&s_rampe_pcb04);
  (void)T06_Pcb04_DefinirSorties(&s_rampe_pcb04, T06F_MASQUE_SORTIES, T06F_NIVEAUX_ETEINTS); /* feu : P0.1 vert, P0.2 rouge */
  if (!T06R_Init(&s_rampe_carte, EssaiRampe_Envoyer, HAL_GetTick()))
  {
    Console_Ecrire("ERREUR : T06R_Init\r\n");
  }
  if (!T06F_Init(T06_Pcb04_EcrireSorties, &s_rampe_pcb04, HAL_GetTick()))
  {
    Console_Ecrire("ERREUR : T06F_Init\r\n");
  }
#endif
  Noeud_Init(HAL_GetTick());
  EssaiT07_Init();
#endif
  /* USER CODE END 2 */

  /* Infinite loop */
  /* USER CODE BEGIN WHILE */
  while (1)
  {
    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */
#if ESSAI_BALAYAGE_DEL
    EssaiDel_Tache();
#else
    uint32_t maintenant = HAL_GetTick();
    Noeud_Tache(maintenant);      /* lit le CAN : heartbeat du RPi, commandes T06 et T07 */
#if (ESA_NOEUD == ESA_NOEUD_BAS)
    T06_Tache(maintenant);        /* balayage IR, 0x300 / 0x301 */
#endif
#if (ESA_NOEUD == ESA_NOEUD_HAUT) && ESSAI_RAMPE
    T06R_Tache(maintenant);       /* detecteur IR de la rampe, 0x310 / 0x311 */
    T06F_Tache(maintenant);       /* feu de la rampe : vert libre, rouge occupee, rouge clignotant non fiable */
#endif
    T07_Tache(maintenant);        /* clignotement et mise a jour des DEL */
    CanEsa_Tache(maintenant);     /* annule les envois CAN bloques */
    EssaiT07_Tache(maintenant);   /* commandes tapees dans la console */
#if (ESA_NOEUD == ESA_NOEUD_BAS)
    EssaiT06_Tache(maintenant);   /* demo : faux RPi T06 -> T07 */
#endif
#endif
    Console_Tache();
  }
  /* USER CODE END 3 */
}

/**
  * @brief System Clock Configuration
  * @retval None
  */
void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Configure the main internal regulator output voltage
  */
  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

  /** Initializes the RCC Oscillators according to the specified parameters
  * in the RCC_OscInitTypeDef structure.
  */
  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;
  RCC_OscInitStruct.HSEState = RCC_HSE_ON;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSE;
  RCC_OscInitStruct.PLL.PLLM = 8;
  RCC_OscInitStruct.PLL.PLLN = 336;
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV2;
  RCC_OscInitStruct.PLL.PLLQ = 7;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }

  /** Initializes the CPU, AHB and APB buses clocks
  */
  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV4;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV2;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_5) != HAL_OK)
  {
    Error_Handler();
  }
}

/* USER CODE BEGIN 4 */

/* USER CODE END 4 */

/**
  * @brief  This function is executed in case of error occurrence.
  * @retval None
  */
void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  /* User can add his own implementation to report the HAL error return state */
  __disable_irq();
  while (1)
  {
  }
  /* USER CODE END Error_Handler_Debug */
}
#ifdef USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
