/*
 * Header file for: Buck_desenhado/PLANTA
 * Generated with : PLECS 5.0.2
 * Generated on   : 23 Dec 2026 08:57:33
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
   float k;                         /* PLANTA/PWM em fatias/k */
   float PLANTA_PM0_x[2];           /* PLANTA */
   bool PLANTA_i1_PM0_s;            /* PLANTA */
   float UHB[2];                    /* PLANTA/Conversor/Sub-cycle average/UHB/UHB */
} PLANTA_ModelStates;
extern PLANTA_ModelStates PLANTA_X;


/* External inputs */
typedef struct
{
   float d;                         /* PLANTA/d */
   float i_extra;                   /* PLANTA/i_extra */
} PLANTA_ExternalInputs;
extern PLANTA_ExternalInputs PLANTA_U;


/* External outputs */
typedef struct
{
   float iL;                        /* PLANTA/iL */
   float vo;                        /* PLANTA/vo */
} PLANTA_ExternalOutputs;
extern PLANTA_ExternalOutputs PLANTA_Y;


/* Block outputs */
typedef struct
{
   float Sat1;                      /* PLANTA/PWM em fatias/Sat1 */
   float Sat2;                      /* PLANTA/PWM em fatias/Sat2 */
   float UHB;                       /* PLANTA/Conversor/Sub-cycle average/UHB/UHB */
   float UHB_i1;                    /* PLANTA/Conversor/Sub-cycle average/UHB/UHB */
   float N_2;                       /* PLANTA/PWM em fatias/N\/2 */
   float k;                         /* PLANTA/PWM em fatias/k */
   float S3;                        /* PLANTA/PWM em fatias/S3 */
   float UHB_i2[2];                 /* PLANTA/Conversor/Sub-cycle average/UHB/UHB */
   float S4;                        /* PLANTA/PWM em fatias/S4 */
} PLANTA_BlockOutputs;
extern PLANTA_BlockOutputs PLANTA_B;

/* Entry point functions */
void PLANTA_initialize(float time);
void PLANTA_step(void);
void PLANTA_terminate(void);

#endif /* PLECS_HEADER_PLANTA_h_ */
