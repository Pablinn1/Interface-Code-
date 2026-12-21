/*
 * Header file for: Bancada3_PI_Buck/PLANTA
 * Generated with : PLECS 5.0.2
 * Generated on   : 19 Dec 2026 01:34:30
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
   float PLANTA_PM0_x[2];           /* PLANTA */
} PLANTA_ModelStates;
extern PLANTA_ModelStates PLANTA_X;


/* External inputs */
typedef struct
{
   float d;                         /* PLANTA/d */
   float i_carga;                   /* PLANTA/i_carga */
} PLANTA_ExternalInputs;
extern PLANTA_ExternalInputs PLANTA_U;


/* External outputs */
typedef struct
{
   float vo;                        /* PLANTA/vo */
   float iL;                        /* PLANTA/iL */
} PLANTA_ExternalOutputs;
extern PLANTA_ExternalOutputs PLANTA_Y;


/* Entry point functions */
void PLANTA_initialize(float time);
void PLANTA_step(void);
void PLANTA_terminate(void);

#endif /* PLECS_HEADER_PLANTA_h_ */
