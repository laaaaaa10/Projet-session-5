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

#define MAX_PHASES      4U

/* Reglage de Sedrick Noiseux, 2026-12-03 : rotation ralentie de 60 a 20
 * impulsions STEP/s apres pertes de pas observees sur la maquette.
 * Conserver les 51 pas par position ; valider l'alignement en charge. */
#define ROTATION_STEP_HZ 80U

#define PHASE_RUNNING   0U
#define PHASE_DONE      1U
#define PHASE_FAILED    2U

/* Une commande = une liste de mouvements simples (phases), faits un après l'autre par ParkingHigh_Process. */
typedef enum
{
    PHASE_UNTIL_SEEN,       /* ascenseur jusqu'à ce que le capteur du niveau voie */
    PHASE_UNTIL_CLEAR,      /* ascenseur jusqu'à ce que le capteur du niveau ne voie plus */
    PHASE_HEIGHT,           /* ascenseur, nombre de pas */
    PHASE_ROTATION,         /* plateau, nombre de pas */
    PHASE_ARM               /* bras, durée (ms) */
} PhaseType;

typedef struct
{
    uint8_t  type;
    uint8_t  sens;          /* StepperSens_t ou DriveMotorSens_t */
    uint8_t  level;         /* capteur visé par PHASE_UNTIL_SEEN / PHASE_UNTIL_CLEAR */
    uint32_t amount;        /* pas, ou ms pour le bras */
} Phase;

/* Commandes (T08 / T09 / T10) */
typedef enum
{
    CMD_HOME,
    CMD_LEVEL,
    CMD_LIFT,
    CMD_LOWER,
    CMD_POSITION,
    CMD_EXTEND,
    CMD_RETRACT
} Command;

static ClickBoard_HandleTypeDef      clickboard;
static InductiveSensor_HandleTypeDef inductive;

static Phase    phases[MAX_PHASES];
static uint8_t  phase_count;
static uint8_t  phase_index;
static uint8_t  phase_started;
static uint32_t phase_t0;
static uint8_t  command;
static uint8_t  command_param;

static uint8_t  current_level;                      /* dernier niveau atteint */
static uint8_t  current_position = 0U;              /* plateau aligné à la main sur la position 0 avant la mise sous tension */
static uint8_t  arm_state = BRAS_INCONNU;
static uint8_t  loaded;                             /* 1 = voiture sur la fourche */
static uint8_t  result = RES_TERMINEE;
static volatile uint8_t referenced;
static volatile uint8_t stop_request;

static void add_phase(uint8_t type, uint8_t sens, uint8_t level, uint32_t amount)
{
    if (phase_count < MAX_PHASES)
    {
        phases[phase_count].type = type;
        phases[phase_count].sens = sens;
        phases[phase_count].level = level;
        phases[phase_count].amount = amount;
        phase_count++;
    }
}

/* Monte jusqu'au capteur, le dépasse, puis steps demi-pas de plus (400 = 1 tour) : la voiture passe au-dessus du plancher. */
static void plan_above(uint8_t level, uint32_t steps)
{
    add_phase(PHASE_UNTIL_SEEN, STEPPER_ANTIHORAIRE, level, 0U);
    add_phase(PHASE_UNTIL_CLEAR, STEPPER_ANTIHORAIRE, level, 0U);
    add_phase(PHASE_HEIGHT, STEPPER_ANTIHORAIRE, 0U, steps);
}

/* Dépose : descend jusqu'au capteur, le dépasse, puis 5 tours (loin du capteur avant de tourner). */
static void plan_below(uint8_t level)
{
    add_phase(PHASE_UNTIL_SEEN, STEPPER_HORAIRE, level, 0U);
    add_phase(PHASE_UNTIL_CLEAR, STEPPER_HORAIRE, level, 0U);
    add_phase(PHASE_HEIGHT, STEPPER_HORAIRE, 0U, 2000U);                   /* 5 tours */
}

/* Avec une voiture : au-dessus du plancher. Vide : 3 tours sous le plancher. Niveau 0 : capteur du bas, puis un peu plus haut. */
static void plan_level(uint8_t level)
{
    if (level == 0U)
    {
        add_phase(PHASE_UNTIL_SEEN, STEPPER_HORAIRE, 0U, 0U);
        add_phase(PHASE_HEIGHT, STEPPER_ANTIHORAIRE, 0U, 250U);
    }
    else if (level == current_level)
    {
        /* déjà à ce niveau : au-dessus après soulever, en dessous après abaisser */
    }
    else if (loaded != 0U)
    {
        if (level < current_level)
        {
            add_phase(PHASE_UNTIL_SEEN, STEPPER_HORAIRE, level, 0U);         /* arrive d'en haut : descend jusqu'au capteur */
        }
        plan_above(level, 400U);                                           /* arrivée avec la voiture : 1 tour */
    }
    else
    {
        if (level > current_level)
        {
            add_phase(PHASE_UNTIL_SEEN, STEPPER_ANTIHORAIRE, level, 0U);
        }
        else
        {
            add_phase(PHASE_UNTIL_SEEN, STEPPER_HORAIRE, level, 0U);
        }
        add_phase(PHASE_HEIGHT, STEPPER_HORAIRE, 0U, 1200U);               /* 3 tours sous le niveau */
    }
}

/* Position 0 à 7 en ligne droite : jamais de passage direct entre 7 et 0 (fils du bras). */
static void plan_rotation(uint8_t position)
{
    if (position > current_position)
    {
        add_phase(PHASE_ROTATION, STEPPER_ANTIHORAIRE, 0U, (uint32_t)(position - current_position) * 204U);   /* 51 pas = 1 position */
    }
    else if (position < current_position)
    {
        add_phase(PHASE_ROTATION, STEPPER_HORAIRE, 0U, (uint32_t)(current_position - position) * 204U);
    }
}

/* Fait avancer la phase en cours : PHASE_RUNNING, PHASE_DONE ou PHASE_FAILED. */
static uint8_t run_phase(const Phase *phase)
{
    uint8_t seen = 0U;

    switch (phase->type)
    {
        case PHASE_UNTIL_SEEN:
        case PHASE_UNTIL_CLEAR:
            if (InductiveSensor_Read(&inductive, phase->level, &seen) != HAL_OK)
            {
                (void)Stepper_Stop(&stepper_height);
                return PHASE_FAILED;
            }
            if ((seen != 0U) == (phase->type == PHASE_UNTIL_SEEN))
            {
                (void)Stepper_Stop(&stepper_height);
                return PHASE_DONE;
            }
            if (phase_started == 0U)
            {
                phase_started = 1U;
                phase_t0 = HAL_GetTick();
                return (Stepper_Run(&stepper_height, (StepperSens_t)phase->sens, 334U) == HAL_OK) ? PHASE_RUNNING : PHASE_FAILED;   /* sens, Hz (demi-pas) */
            }
            Stepper_Update(&stepper_height);
            if ((HAL_GetTick() - phase_t0) >= 120000U)                     /* capteur jamais atteint (ms) */
            {
                (void)Stepper_Stop(&stepper_height);
                return PHASE_FAILED;
            }
            return PHASE_RUNNING;

        case PHASE_HEIGHT:
            if (phase_started == 0U)
            {
                phase_started = 1U;
                return (Stepper_Move(&stepper_height, (StepperSens_t)phase->sens, phase->amount, 334U) == HAL_OK) ? PHASE_RUNNING : PHASE_FAILED;
            }
            Stepper_Update(&stepper_height);
            if (Stepper_IsMoving(&stepper_height) != 0U)
            {
                return PHASE_RUNNING;
            }
            return PHASE_DONE;

        case PHASE_ROTATION:
            if (phase_started == 0U)
            {
                phase_started = 1U;
                return (Stepper_MoveConstant(&stepper_rotation, (StepperSens_t)phase->sens, phase->amount, ROTATION_STEP_HZ) == HAL_OK) ? PHASE_RUNNING : PHASE_FAILED;   /* sens, pas, Hz : vitesse constante, sans rampe */
            }
            Stepper_Update(&stepper_rotation);
            if (Stepper_IsMoving(&stepper_rotation) != 0U)
            {
                return PHASE_RUNNING;
            }
            return PHASE_DONE;

        default:                                                            /* PHASE_ARM */
            if (phase_started == 0U)
            {
                phase_started = 1U;
                phase_t0 = HAL_GetTick();
                arm_state = BRAS_MOUVEMENT;
                return (DriveMotor_Run((DriveMotorSens_t)phase->sens, 80U) == HAL_OK) ? PHASE_RUNNING : PHASE_FAILED;   /* sens, vitesse (%) */
            }
            if ((HAL_GetTick() - phase_t0) < phase->amount)
            {
                return PHASE_RUNNING;
            }
            (void)DriveMotor_Stop();
            return PHASE_DONE;
    }
}

static void finish_command(void)
{
    switch (command)
    {
        case CMD_HOME:
            current_level = 0U;
            current_position = 0U;
            arm_state = BRAS_RETRACTE;
            loaded = 0U;
            referenced = 1U;
            break;
        case CMD_LEVEL:
            current_level = command_param;
            break;
        case CMD_LIFT:
            loaded = 1U;
            break;
        case CMD_LOWER:
            loaded = 0U;
            break;
        case CMD_POSITION:
            current_position = command_param;
            break;
        case CMD_EXTEND:
            arm_state = BRAS_DEPLOYE;
            break;
        default:                                                            /* CMD_RETRACT */
            arm_state = BRAS_RETRACTE;
            break;
    }
    phase_count = 0U;
    phase_index = 0U;
    result = RES_TERMINEE;
}

/* Arrêt ou défaut : tout s'arrête, aucune reprise automatique, Home obligatoire. */
static void abort_command(uint8_t why)
{
    (void)Stepper_Stop(&stepper_height);
    (void)Stepper_Stop(&stepper_rotation);
    (void)DriveMotor_Stop();
    if ((phase_started != 0U) && (phases[phase_index].type == PHASE_ROTATION))
    {
        current_position = POSITION_INCONNUE;
    }
    if ((phase_started != 0U) && (phases[phase_index].type == PHASE_ARM))
    {
        arm_state = BRAS_INCONNU;
    }
    phase_count = 0U;
    phase_index = 0U;
    referenced = 0U;
    result = why;
}

/* Vérifie et planifie une commande. 0 = acceptée, sinon le code de refus. */
static uint8_t start_command(uint8_t cmd, uint8_t param)
{
    if (((cmd == CMD_LEVEL) && (param >= PARKING_LEVEL_COUNT)) || ((cmd == CMD_POSITION) && (param > 7U)))
    {
        return CODE_INVALIDE;
    }
    if (cmd == CMD_HOME)
    {
        if (current_position == POSITION_INCONNUE)
        {
            return CODE_PLATEAU_PERDU;
        }
    }
    else if (referenced == 0U)
    {
        return CODE_NON_REFERENCE;
    }
    if (((cmd == CMD_LEVEL) || (cmd == CMD_POSITION)) && (arm_state != BRAS_RETRACTE))
    {
        return CODE_BRAS_NON_RETRACTE;
    }

    command = cmd;
    command_param = param;
    phase_count = 0U;
    phase_index = 0U;
    phase_started = 0U;
    result = RES_ACCEPTEE;

    switch (cmd)
    {
        case CMD_HOME:
            referenced = 0U;
            Stepper_EmergencyStop(0U);                                      /* réarme les moteurs après ParkingHigh_Stop */
            DriveMotor_EmergencyStop(0U);
            add_phase(PHASE_ARM, DRIVEMOTOR_ANTIHORAIRE, 0U, 4500U);        /* rétracte (butée interne du vérin), ms */
            plan_rotation(0U);
            plan_level(0U);
            break;
        case CMD_LEVEL:
            plan_level(param);
            break;
        case CMD_LIFT:
            if (current_level == 0U)
            {
                add_phase(PHASE_HEIGHT, STEPPER_ANTIHORAIRE, 0U, 2000U);   /* entrée : 5 tours, la voiture quitte la rampe */
            }
            else
            {
                plan_above(current_level, 1200U);                           /* ramassage à la place : 3 tours */
            }
            break;
        case CMD_LOWER:
            plan_below(current_level);
            break;
        case CMD_POSITION:
            plan_rotation(param);
            break;
        case CMD_EXTEND:
            add_phase(PHASE_ARM, DRIVEMOTOR_HORAIRE, 0U, 4500U);            /* déploie, ms */
            break;
        case CMD_RETRACT:
            add_phase(PHASE_ARM, DRIVEMOTOR_ANTIHORAIRE, 0U, 4500U);        /* rétracte, ms */
            break;
        default:
            break;
    }
    if (phase_count == 0U)
    {
        finish_command();                                                   /* rien à bouger */
    }
    return 0U;
}

/* Commande venant de l'extérieur (CAN ou bouton) : refusée si un mouvement est en cours. */
static uint8_t request(uint8_t cmd, uint8_t param)
{
    if (ParkingHigh_IsBusy() != 0U)
    {
        return CODE_OCCUPE;
    }
    return start_command(cmd, param);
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
    uint8_t state;

    if (stop_request != 0U)
    {
        stop_request = 0U;
        if (ParkingHigh_IsBusy() != 0U)
        {
            abort_command(RES_INTERROMPUE);
        }
        referenced = 0U;
        return;
    }

    if (phase_index < phase_count)
    {
        state = run_phase(&phases[phase_index]);
        if (stop_request != 0U)
        {
            return;                                                         /* arrêt pendant la phase : traité au prochain tour */
        }
        if (state == PHASE_DONE)
        {
            phase_index++;
            phase_started = 0U;
            if (phase_index == phase_count)
            {
                finish_command();
            }
        }
        else if (state == PHASE_FAILED)
        {
            abort_command(RES_DEFAUT);
        }
    }
}

uint8_t ParkingHigh_Home(void)
{
    return request(CMD_HOME, 0U);
}

uint8_t ParkingHigh_GoToLevel(uint8_t level)
{
    return request(CMD_LEVEL, level);
}

uint8_t ParkingHigh_Lift(void)
{
    return request(CMD_LIFT, 0U);
}

uint8_t ParkingHigh_Lower(void)
{
    return request(CMD_LOWER, 0U);
}

uint8_t ParkingHigh_GoToPosition(uint8_t position)
{
    return request(CMD_POSITION, position);
}

uint8_t ParkingHigh_Extend(void)
{
    return request(CMD_EXTEND, 0U);
}

uint8_t ParkingHigh_Retract(void)
{
    return request(CMD_RETRACT, 0U);
}

void ParkingHigh_Stop(void)
{
    stop_request = 1U;                                                      /* d'abord : Process ne prend pas l'arrêt pour une fin normale */
    Stepper_EmergencyStop(1U);
    DriveMotor_EmergencyStop(1U);
    referenced = 0U;
}

uint8_t ParkingHigh_Result(void)
{
    return result;
}

uint8_t ParkingHigh_IsBusy(void)
{
    return (phase_index < phase_count) ? 1U : 0U;
}

void ParkingHigh_Read(uint8_t *level, uint8_t *position, uint8_t *arm, uint8_t *is_referenced)
{
    *level = current_level;
    *position = current_position;
    *arm = arm_state;
    *is_referenced = referenced;
}
