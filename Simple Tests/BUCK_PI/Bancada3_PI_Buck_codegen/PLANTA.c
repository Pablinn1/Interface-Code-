/*
 * Implementation file for: Bancada3_PI_Buck/PLANTA
 * Generated with         : PLECS 5.0.2
 * Generated on           : 19 Dec 2026 01:34:30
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
static float * _RESTRICT PLANTA_PM0_x;
static float PLANTA_PM0_tmpX[2] _ALIGN;
static float PLANTA_PM0_prevX[2] _ALIGN;
static float PLANTA_PM0_u[2] _ALIGN;
static float PLANTA_PM0_prevU[2] _ALIGN;
static float PLANTA_PM0_y[2] _ALIGN;
static size_t PLANTA_PM0_topoIdx;
static char PLANTA_PM0_withDiracs;
static const size_t PM0_Ad_0_rowPtr[] = {
   0,2,4
};
static const size_t PM0_Ad_0_colIdx[] = {
   0,1,0,1
};
static const float PM0_Ad_0_data[] _ALIGN = {
   0.942312944f,-0.214489434f,0.214489434f,0.931802962f
};
static const size_t PM0_Bd0_0_rowPtr[] = {
   0,2,4
};
static const size_t PM0_Bd0_0_colIdx[] = {
   0,1,0,1
};
static const float PM0_Bd0_0_data[] _ALIGN = {
   0.10970275f,0.021734544f,0.0164667519f,-0.107002517f
};
static const size_t PM0_Bd1_0_rowPtr[] = {
   0,2,4
};
static const size_t PM0_Bd1_0_colIdx[] = {
   0,1,0,1
};
static const float PM0_Bd1_0_data[] _ALIGN = {
   0.111892196f,0.013793017f,0.00833633733f,-0.109967226f
};
static const size_t * const PM0_Ad_rowPtr[] = {
   PM0_Ad_0_rowPtr
};
static const size_t * const PM0_Ad_colIdx[] = {
   PM0_Ad_0_colIdx
};
static const float * const PLANTA_PM0_Ad_data[] = {
   PM0_Ad_0_data
};
static const size_t * const PM0_Bd0_rowPtr[] = {
   PM0_Bd0_0_rowPtr
};
static const size_t * const PM0_Bd0_colIdx[] = {
   PM0_Bd0_0_colIdx
};
static const float * const PLANTA_PM0_Bd0_data[] = {
   PM0_Bd0_0_data
};
static const size_t * const PM0_Bd1_rowPtr[] = {
   PM0_Bd1_0_rowPtr
};
static const size_t * const PM0_Bd1_colIdx[] = {
   PM0_Bd1_0_colIdx
};
static const float * const PLANTA_PM0_Bd1_data[] = {
   PM0_Bd1_0_data
};
static size_t PLANTA_PM0_conductionMasks[1]={
   0
};
static size_t PLANTA_PM0_directionMasks[1]={
   0
};
static void PLANTA_PM0_update(const float * _RESTRICT aAd_data,
                              const float * _RESTRICT aBd0_data,
                              const float * _RESTRICT aBd1_data,
                              float * _RESTRICT x)
{
   const float * _RESTRICT Ad_data = _ASSUME_ALIGNED(aAd_data);
   const float * _RESTRICT Bd0_data = _ASSUME_ALIGNED(aBd0_data);
   const float * _RESTRICT Bd1_data = _ASSUME_ALIGNED(aBd1_data);
   const float * _RESTRICT prevX = PLANTA_PM0_prevX;
   size_t i;
   for (i = 0; i < 2; ++i)
   {
      x[i] = 0;
      {
         const size_t *rowPtr = PM0_Ad_rowPtr[PLANTA_PM0_topoIdx];
         const size_t *colIdx = PM0_Ad_colIdx[PLANTA_PM0_topoIdx];
         size_t j;
         for (j = rowPtr[i]; j < rowPtr[i+1]; ++j)
            *(x+i) += Ad_data[j]*prevX[colIdx[j]];
      }
      {
         const size_t *rowPtr = PM0_Bd0_rowPtr[PLANTA_PM0_topoIdx];
         const size_t *colIdx = PM0_Bd0_colIdx[PLANTA_PM0_topoIdx];
         size_t j;
         for (j = rowPtr[i]; j < rowPtr[i+1]; ++j)
            *(x+i) += Bd0_data[j]*PLANTA_PM0_prevU[colIdx[j]];
      }
      {
         const size_t *rowPtr = PM0_Bd1_rowPtr[PLANTA_PM0_topoIdx];
         const size_t *colIdx = PM0_Bd1_colIdx[PLANTA_PM0_topoIdx];
         size_t j;
         for (j = rowPtr[i]; j < rowPtr[i+1]; ++j)
            *(x+i) += Bd1_data[j]*PLANTA_PM0_u[colIdx[j]];
      }
   }
}
static char PLANTA_first;
static uint32_t PLANTA_tickLo;
static int32_t PLANTA_tickHi;
PLANTA_ExternalInputs PLANTA_U;
PLANTA_ExternalOutputs PLANTA_Y;
PLANTA_ModelStates PLANTA_X _ALIGN;
const char * PLANTA_errorStatus;
const float PLANTA_sampleTime = 5e-05f;
const char * const PLANTA_checksum =
   "76356a1ce23c5bd00c7dcdcc082c10fdbfea7c2a";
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

   /* Initialization for Subsystem : 'PLANTA' */
   PLANTA_PM0_topoIdx = 0;
   PLANTA_X.PLANTA_PM0_x[0] = 0;
   PLANTA_X.PLANTA_PM0_x[1] = 0;
   PLANTA_PM0_x = &PLANTA_X.PLANTA_PM0_x[0];
   PLANTA_first = 1;
}

void PLANTA_step(void)
{
   if (PLANTA_errorStatus)
   {
      return;
   }

   /* Electrical model */
   if (!PLANTA_first)
   {
      memcpy(PLANTA_PM0_prevX,PLANTA_PM0_x,2*sizeof(float));
      PLANTA_PM0_update(PLANTA_PM0_Ad_data[PLANTA_PM0_topoIdx],
                        PLANTA_PM0_Bd0_data[PLANTA_PM0_topoIdx],
                        PLANTA_PM0_Bd1_data[PLANTA_PM0_topoIdx],PLANTA_PM0_x);
   }


   /* Electrical model input */
   /* Current Source (Controlled) : 'PLANTA/Icarga'
    * incorporates
    *  Signal Inport : 'PLANTA/i_carga'
    */
   PLANTA_PM0_u[1]=PLANTA_U.i_carga;
   /* End of electrical model input */
   PLANTA_PM0_y[0] = 1.f*PLANTA_PM0_x[0];
   PLANTA_PM0_y[1] = 0.0495049505f*PLANTA_PM0_x[0]+0.99009901f*
                     PLANTA_PM0_x[1]-0.0495049505f*PLANTA_PM0_u[1];
   /* End of electrical model output */

   /* End of electrical model */


   /* Global output signals */
   PLANTA_Y.vo = PLANTA_PM0_y[1];
   PLANTA_Y.iL = PLANTA_PM0_y[0];

   PLANTA_first = 0;
   if (PLANTA_errorStatus)
   {
      return;
   }

   /* Update for Subsystem : 'PLANTA' */


   /* Electrical model input */
   /* Voltage Source (Controlled) : 'PLANTA/Vmedia'
    * incorporates
    *  Signal Inport : 'PLANTA/d'
    *  Gain : 'PLANTA/Vin (12 V)'
    */
   PLANTA_PM0_u[0]=12.f*PLANTA_U.d;
   /* End of electrical model input */
   memcpy(PLANTA_PM0_prevU,PLANTA_PM0_u,2*sizeof(float));
}

void PLANTA_terminate(void)
{
}
