/*
 * Implementation file for: HIL_PWM_de_fora/PLANTA
 * Generated with         : PLECS 5.0.2
 * Generated on           : 23 Dec 2026 09:58:45
 */
#include "PLANTA.h"
#ifndef PLECS_HEADER_PLANTA_h_
#error The wrong header file "PLANTA.h" was included. Please check your
#error include path to see whether this file name conflicts with the name
#error of another header file.
#endif /* PLECS_HEADER_PLANTA_h_ */
#if defined(__GNUC__) && (__GNUC__ > 4)
#   define _ALIGNMENT 16
#   define _RESTRICT __restrict
#   define _ALIGN __attribute__((aligned(_ALIGNMENT)))
#   if defined(__clang__)
#      if __has_builtin(__builtin_assume_aligned)
#         define _ASSUME_ALIGNED(a) __builtin_assume_aligned(a, _ALIGNMENT)
#      else
#         define _ASSUME_ALIGNED(a) a
#      endif
#   else
#      define _ASSUME_ALIGNED(a) __builtin_assume_aligned(a, _ALIGNMENT)
#   endif
#else
#   ifndef _RESTRICT
#      define _RESTRICT
#   endif
#   ifndef _ALIGN
#      define _ALIGN
#   endif
#   ifndef _ASSUME_ALIGNED
#      define _ASSUME_ALIGNED(a) a
#   endif
#endif
#include <stdint.h>
#include <stdbool.h>
#include <math.h>
#include <string.h>
#define PLECSRunTimeError(msg) PLANTA_errorStatus = msg
#define PLANTA_UNCONNECTED 0
static uint32_t PLANTA_tickLo;
static int32_t PLANTA_tickHi;
PLANTA_ExternalInputs PLANTA_U;
PLANTA_ExternalOutputs PLANTA_Y;
PLANTA_ModelStates PLANTA_X _ALIGN;
const char * PLANTA_errorStatus;
const float PLANTA_sampleTime = 4e-05f;
const char * const PLANTA_checksum =
   "4463fc9fe7c1e63f70f551329f0f0ea7102c109e";
void PLANTA_initialize(float time)
{
   float remainder;
   PLANTA_errorStatus = NULL;
   PLANTA_tickHi = floor(time/(4294967296.0*PLANTA_sampleTime));
   remainder = time - PLANTA_tickHi*4294967296.0*PLANTA_sampleTime;
   PLANTA_tickLo = floor(remainder/PLANTA_sampleTime + .5);
   remainder -= PLANTA_tickLo*PLANTA_sampleTime;
   if (fabsf(remainder) > 1e-6*fabsf(time))
   {
      PLANTA_errorStatus =
         "Start time must be an integer multiple of the base sample time.";
   }
   memset(&PLANTA_X, 0, sizeof(PLANTA_X));

   /* Initialization for Discrete State Space : 'PLANTA/Buck' */
   PLANTA_X.Buck[0] = 0.f;
   PLANTA_X.Buck[1] = 0.f;
}

void PLANTA_step(void)
{
   if (PLANTA_errorStatus)
   {
      return;
   }

   /* Global output signals */
   PLANTA_Y.iL = +(1.f)*PLANTA_X.Buck[0]+(0.f)*PLANTA_X.Buck[1];
   PLANTA_Y.vo = +(0.f)*PLANTA_X.Buck[0]+(1.f)*PLANTA_X.Buck[1];

   if (PLANTA_errorStatus)
   {
      return;
   }

   /* Update for Discrete State Space : 'PLANTA/Buck' */
   {
      float stateUpdate[2];
      stateUpdate[0] =
         +(0.992098673f-
           1.f)*PLANTA_X.Buck[0]+(-0.0392358568f)*PLANTA_X.Buck[1]+
         (0.957463217f)*
         PLANTA_U.d;
      stateUpdate[1] = +(0.392358568f)*PLANTA_X.Buck[0]+
                       (0.959402126f-
                        1.f)*PLANTA_X.Buck[1]+(0.189631846f)*PLANTA_U.d;
      PLANTA_X.Buck[0] += stateUpdate[0];
      PLANTA_X.Buck[1] += stateUpdate[1];
   }
}

void PLANTA_terminate(void)
{
}
