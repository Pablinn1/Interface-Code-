/*
 * Header file for: HIL_PWM_de_fora/PLANTA
 * Generated with : PLECS 5.0.2
 * Generated on   : 23 Dec 2026 09:58:45
 */
#ifndef PLECS_HEADER_PLANTA_h_
#define PLECS_HEADER_PLANTA_h_

#include <stdbool.h>
#include <stdint.h>

/* Model floating point type */
typedef float PLANTA_FloatType;

/* Model checksum */
extern const char * const PLANTA_checksum;

/* Model error status */
extern const char * PLANTA_errorStatus;


/* Model sample time */
extern const float PLANTA_sampleTime;


/*
 * Model states */
typedef struct
{
   float Buck[2];                   /* PLANTA/Buck */
} PLANTA_ModelStates;
extern PLANTA_ModelStates PLANTA_X;


/* External inputs */
typedef struct
{
   float d;                         /* PLANTA/d */
} PLANTA_ExternalInputs;
extern PLANTA_ExternalInputs PLANTA_U;


/* External outputs */
typedef struct
{
   float iL;                        /* PLANTA/iL */
   float vo;                        /* PLANTA/vo */
} PLANTA_ExternalOutputs;
extern PLANTA_ExternalOutputs PLANTA_Y;


/* Entry point functions */
void PLANTA_initialize(float time);
void PLANTA_step(void);
void PLANTA_terminate(void);

#endif /* PLECS_HEADER_PLANTA_h_ */
