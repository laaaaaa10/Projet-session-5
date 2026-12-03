/* Banc logiciel du vrai firmware Borne. Auteur : Sedrick Noiseux, 2026-12-02.
 * Seules les frontières HAL sont remplacées ; CAN, T01, T05, T07 et supervision
 * sont compilés à partir de prog/stm32_borne. Aucun résultat matériel déduit. */
#include "noeud_borne.h"
#include "impression.h"
#include "luminosite.h"
#include "t07_del.h"
#include <assert.h>
#include <string.h>
static CAN_TypeDef can_regs;
CAN_HandleTypeDef hcan1 = {&can_regs};
UART_HandleTypeDef huart3 = {(void *)3, HAL_UART_STATE_READY};
ADC_HandleTypeDef hadc1 = {(void *)1};
SPI_HandleTypeDef hspi1 = {NULL, HAL_SPI_STATE_READY};
static uint32_t tick, adc, erreur_can;
static int libre, erreur_tx, recu, compteur_tx, impressions, abandon, spi_count;
static uint16_t taille_billet;
static CAN_RxHeaderTypeDef rx_header;
static uint8_t rx_data[8], spi_data[136];
static TrameCan tx[2048];
void HAL_CAN_ErrorCallback(CAN_HandleTypeDef *);
void HAL_CAN_RxFifo0MsgPendingCallback(CAN_HandleTypeDef *);
void HAL_UART_TxCpltCallback(UART_HandleTypeDef *);
void HAL_UART_ErrorCallback(UART_HandleTypeDef *);
uint32_t HAL_GetTick(void) { return tick; }
uint32_t HAL_CAN_GetError(const CAN_HandleTypeDef *h) {(void)h;return erreur_can;}
HAL_StatusTypeDef HAL_CAN_ConfigFilter(CAN_HandleTypeDef *h,CAN_FilterTypeDef *f) {
 (void)h; assert(f->FilterMaskIdLow == 6u); return HAL_OK;
}
HAL_StatusTypeDef HAL_CAN_Start(CAN_HandleTypeDef *h) { (void)h; return HAL_OK; }
HAL_StatusTypeDef HAL_CAN_ActivateNotification(CAN_HandleTypeDef *h,uint32_t x) { (void)h;(void)x;return HAL_OK; }
uint32_t HAL_CAN_GetTxMailboxesFreeLevel(const CAN_HandleTypeDef *h) { (void)h;return (uint32_t)libre; }
HAL_StatusTypeDef HAL_CAN_AddTxMessage(CAN_HandleTypeDef *h,const CAN_TxHeaderTypeDef *v,const uint8_t *d,uint32_t *m) {
 (void)h;*m=1u;
 if(erreur_tx) return HAL_ERROR;
 assert(libre && compteur_tx<2048 && v->IDE==CAN_ID_STD && v->RTR==CAN_RTR_DATA && v->DLC<=8);
 tx[compteur_tx].id=(uint16_t)v->StdId;tx[compteur_tx].dlc=(uint8_t)v->DLC;
 memcpy(tx[compteur_tx++].data,d,8);return HAL_OK;
}
uint32_t HAL_CAN_GetRxFifoFillLevel(const CAN_HandleTypeDef *h,uint32_t f) {(void)h;(void)f;return (uint32_t)recu;}
HAL_StatusTypeDef HAL_CAN_GetRxMessage(CAN_HandleTypeDef *h,uint32_t f,CAN_RxHeaderTypeDef *v,uint8_t *d) {
 (void)h;(void)f;*v=rx_header;memcpy(d,rx_data,8);recu=0;return HAL_OK;
}
HAL_StatusTypeDef HAL_UART_Transmit_IT(UART_HandleTypeDef *h,const uint8_t *d,uint16_t n) {
 (void)d;if(h->gState!=HAL_UART_STATE_READY) return HAL_BUSY;
 impressions++;taille_billet=n;h->gState=HAL_UART_STATE_BUSY_TX;return HAL_OK;
}
HAL_StatusTypeDef HAL_UART_AbortTransmit(UART_HandleTypeDef *h) {h->gState=HAL_UART_STATE_READY;abandon++;return HAL_OK;}
HAL_StatusTypeDef HAL_ADC_Start(ADC_HandleTypeDef *h) {(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_ADC_Stop(ADC_HandleTypeDef *h) {(void)h;return HAL_OK;}
uint32_t HAL_ADC_GetValue(ADC_HandleTypeDef *h) {(void)h;return adc;}
int mock_adc_ready(void) {return 1;}
HAL_SPI_StateTypeDef HAL_SPI_GetState(const SPI_HandleTypeDef *h) {return h->State;}
HAL_StatusTypeDef HAL_SPI_Transmit(SPI_HandleTypeDef *h,const uint8_t *d,uint16_t n,uint32_t t) {
 (void)h;(void)t;assert(n==68);memcpy(spi_data,d,n);spi_count++;return HAL_OK;
}
HAL_StatusTypeDef HAL_SPI_Transmit_DMA(SPI_HandleTypeDef *h,const uint8_t *d,uint16_t n) {return HAL_SPI_Transmit(h,d,n,10);}
void banc_reset(uint32_t temps) {
 tick=temps;adc=2048;erreur_can=0;libre=3;erreur_tx=recu=compteur_tx=impressions=abandon=spi_count=0;
 taille_billet=0;can_regs.ESR=0;huart3.gState=HAL_UART_STATE_READY;
 hspi1.State=HAL_SPI_STATE_READY;T07_DefinirSurcouche(NULL);
 assert(CanBorne_Init(&hcan1));Impression_Init();Luminosite_Init();NoeudBorne_Init(&hspi1);
}
void banc_reception(uint16_t id,const uint8_t *d,uint8_t n,int ide,int rtr) {
 rx_header=(CAN_RxHeaderTypeDef){.StdId=id,.DLC=n,.IDE=(uint32_t)ide,.RTR=(uint32_t)rtr};
 memset(rx_data,0,8);memcpy(rx_data,d,n<=8?n:8);recu=1;HAL_CAN_RxFifo0MsgPendingCallback(&hcan1);
}
void banc_tour(uint32_t temps) {tick=temps;NoeudBorne_Task();}
void banc_fin_uart(int succes) {huart3.gState=HAL_UART_STATE_READY;if(succes)HAL_UART_TxCpltCallback(&huart3);else HAL_UART_ErrorCallback(&huart3);}
void banc_libre(int n) {libre=n;}
void banc_erreur_tx(int e) {erreur_tx=e;}
void banc_fifo_perdue(void) {erreur_can=HAL_CAN_ERROR_RX_FOV0;HAL_CAN_ErrorCallback(&hcan1);}
void banc_bus_off(int actif) {can_regs.ESR=actif?CAN_ESR_BOFF:0;}
void banc_adc(uint32_t a) {adc=a;}
void banc_spi_occupe(int b) {hspi1.State=b?HAL_SPI_STATE_BUSY_TX:HAL_SPI_STATE_READY;}
void banc_effacer_trace(void) {compteur_tx=0;}
int banc_nb_tx(void) {return compteur_tx;}
int banc_id(int i) {return tx[i].id;}
int banc_dlc(int i) {return tx[i].dlc;}
int banc_octet(int i,int j) {return tx[i].data[j];}
int banc_spi_octet(int i) {return spi_data[i];}
int banc_impressions(void) {return impressions;}
int banc_taille_billet(void) {return taille_billet;}
int banc_abandons(void) {return abandon;}
int banc_spi_envois(void) {return spi_count;}
uint32_t banc_rx_perdues(void) {return CanBorne_LireStats().rx_perdues;}
uint32_t banc_rx_invalides(void) {return CanBorne_LireStats().rx_invalides;}
