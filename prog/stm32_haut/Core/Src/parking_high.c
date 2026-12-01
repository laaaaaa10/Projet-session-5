/*
 * parking_high.c
 *
 *  Created on: 25 nov. 2026
 *      Author: Javier Bolduc
 *
 */

#include "parking_high.h"
#include "clickboard_io_mux.h"
#include "inductive_sensor.h"
#include "stepper_motor.h"
#include "drive_motor.h"

#define FLOOR_UNKNOWN   0xFFU
#define RAMP            (-1)    /* position de la rampe : un cran en HORAIRE à partir de la case 1 */

static ClickBoard_HandleTypeDef      clickboard;
static InductiveSensor_HandleTypeDef inductive;
static uint8_t                       floor_sensor;
static uint8_t                       current_floor = FLOOR_UNKNOWN;
static int8_t                        current_pos = 0;     /* plateau aligné à la main sur la case 1 avant la mise sous tension */
static volatile uint8_t              busy;

static uint8_t at_floor(void)
{
    uint8_t seen = 0U;

    (void)InductiveSensor_Read(&inductive, floor_sensor, &seen);
    return seen;
}

/* Étage inconnu : descend. */
static HAL_StatusTypeDef go_to_floor(uint8_t floor)
{
    StepperSens_t sens = ((current_floor != FLOOR_UNKNOWN) && (floor > current_floor)) ? STEPPER_ANTIHORAIRE : STEPPER_HORAIRE;   /* ANTIHORAIRE = monte */
    HAL_StatusTypeDef status;

    if (floor == current_floor)
    {
        return HAL_OK;
    }
    floor_sensor = floor;
    status = Stepper_RotateUntil(&stepper_height, sens, 334U, at_floor, 120000U);   /* sens, Hz (demi-pas), arrêt, timeout (ms) */
    current_floor = (status == HAL_OK) ? floor : FLOOR_UNKNOWN;
    return status;
}

/* Jamais plus d'un tour : les fils du bras ne s'enroulent pas. */
static void rotate_to(int8_t pos)
{
    int16_t diff = (int16_t)pos - (int16_t)current_pos;

    if (diff > 0)
    {
        (void)Stepper_Rotate(&stepper_rotation, STEPPER_ANTIHORAIRE, (uint32_t)diff * 52U, 400U);   /* 52 pas = 1 position, Hz */
    }
    else if (diff < 0)
    {
        (void)Stepper_Rotate(&stepper_rotation, STEPPER_HORAIRE, (uint32_t)(-diff) * 52U, 400U);
    }
    current_pos = pos;
}

/* Monte ou descend l'ascenseur de la hauteur qui soulève la voiture. */
static void lift(StepperSens_t sens)
{
    (void)Stepper_Rotate(&stepper_height, sens, 400U, 334U);   /* 400 pas : à ajuster sur la maquette */
}

/* Fourche sous la voiture, monte, rentre, redescend : la voiture est sur la fourche. */
static HAL_StatusTypeDef take_car(void)
{
    HAL_StatusTypeDef status = DriveMotor_Move(DRIVEMOTOR_ANTIHORAIRE, 80U, 4500U);   /* sort */

    if (status == HAL_OK)
    {
        lift(STEPPER_ANTIHORAIRE);
        status = DriveMotor_Move(DRIVEMOTOR_HORAIRE, 80U, 4500U);                     /* rentre */
    }
    lift(STEPPER_HORAIRE);
    return status;
}

/* Monte, sort, redescend (la voiture se pose), rentre. */
static HAL_StatusTypeDef drop_car(void)
{
    HAL_StatusTypeDef status;

    lift(STEPPER_ANTIHORAIRE);
    status = DriveMotor_Move(DRIVEMOTOR_ANTIHORAIRE, 80U, 4500U);                     /* sort */
    lift(STEPPER_HORAIRE);
    if (status == HAL_OK)
    {
        status = DriveMotor_Move(DRIVEMOTOR_HORAIRE, 80U, 4500U);                     /* rentre */
    }
    return status;
}

/* Case 1-7 -> étage 1, case 8-14 -> étage 2 ; position 0 à 6 sur le plateau. */
static uint8_t space_floor(uint8_t space)
{
    return (uint8_t)(1U + ((space - 1U) / PARKING_SLOTS_PER_FLOOR));
}

static int8_t space_slot(uint8_t space)
{
    return (int8_t)((space - 1U) % PARKING_SLOTS_PER_FLOOR);
}

HAL_StatusTypeDef ParkingHigh_Init(I2C_HandleTypeDef *hi2c)
{
    if ((DriveMotor_Init() != HAL_OK) || (ClickBoard_InitPWM(&clickboard, hi2c) != HAL_OK))
    {
        return HAL_ERROR;
    }
    return InductiveSensor_Init(&inductive, &clickboard);
}

void ParkingHigh_Process(void)
{
}

HAL_StatusTypeDef ParkingHigh_Home(void)
{
    HAL_StatusTypeDef status;

    busy = 1U;
    current_floor = FLOOR_UNKNOWN;
    status = DriveMotor_Move(DRIVEMOTOR_HORAIRE, 80U, 4500U);   /* rentre le bras (butée interne du vérin) */
    if (status == HAL_OK)
    {
        status = go_to_floor(0U);
    }
    busy = 0U;
    return status;
}

HAL_StatusTypeDef ParkingHigh_Store(uint8_t space)
{
    HAL_StatusTypeDef status;

    if ((current_floor == FLOOR_UNKNOWN) || (space < 1U) || (space > PARKING_SPACE_COUNT))
    {
        return HAL_ERROR;
    }

    busy = 1U;
    status = go_to_floor(1U);
    if (status == HAL_OK) { rotate_to(RAMP); }
    if (status == HAL_OK) { status = take_car(); }                         /* rampe d'entrée */
    if (status == HAL_OK) { status = go_to_floor(space_floor(space)); }
    if (status == HAL_OK) { rotate_to(space_slot(space)); }
    if (status == HAL_OK) { status = drop_car(); }
    busy = 0U;
    return status;
}

HAL_StatusTypeDef ParkingHigh_Retrieve(uint8_t space)
{
    HAL_StatusTypeDef status;

    if ((current_floor == FLOOR_UNKNOWN) || (space < 1U) || (space > PARKING_SPACE_COUNT))
    {
        return HAL_ERROR;
    }

    busy = 1U;
    status = go_to_floor(space_floor(space));
    if (status == HAL_OK) { rotate_to(space_slot(space)); }
    if (status == HAL_OK) { status = take_car(); }
    if (status == HAL_OK) { status = go_to_floor(0U); }
    if (status == HAL_OK) { rotate_to(RAMP); }
    if (status == HAL_OK) { status = drop_car(); }                         /* chute de sortie */
    busy = 0U;
    return status;
}

uint8_t ParkingHigh_IsBusy(void)
{
    return busy;
}
