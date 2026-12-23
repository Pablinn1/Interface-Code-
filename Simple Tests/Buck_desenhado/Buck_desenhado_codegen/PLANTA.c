/*
 * Implementation file for: Buck_desenhado/PLANTA
 * Generated with         : PLECS 5.0.2
 * Generated on           : 23 Dec 2026 08:57:33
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
static float PLANTA_PM0_u[4] _ALIGN;
static float PLANTA_PM0_prevU[4] _ALIGN;
static float PLANTA_PM0_y[5] _ALIGN;
static float PLANTA_PM0_gateSignalBuffer[2] _ALIGN;
static float PLANTA_PM0_dcsVoltageSignalBuffer[2] _ALIGN;
static size_t PLANTA_PM0_topoIdx;
static char PLANTA_PM0_withDiracs;
static const size_t PM0_Ad_0_rowPtr[] = {
   0,0,1
};
static const size_t PM0_Ad_0_colIdx[] = {
   1
};
static const float PM0_Ad_0_data[] _ALIGN = {
   0.844908038f
};
static const size_t PM0_Bd0_0_rowPtr[] = {
   0,0,1
};
static const size_t PM0_Bd0_0_colIdx[] = {
   3
};
static const float PM0_Bd0_0_data[] _ALIGN = {
   -0.376844447f
};
static const size_t PM0_Bd1_0_rowPtr[] = {
   0,0,1
};
static const size_t PM0_Bd1_0_colIdx[] = {
   3
};
static const float PM0_Bd1_0_data[] _ALIGN = {
   -0.398615362f
};
static const size_t PM0_C_0_0_rowPtr[] = {
   0,0,0,1
};
static const size_t PM0_C_0_0_colIdx[] = {
   1
};
static const float PM0_C_0_0_data[] _ALIGN = {
   0.99009901f
};
static const size_t PM0_D_0_0_rowPtr[] = {
   0,0,0,1
};
static const size_t PM0_D_0_0_colIdx[] = {
   3
};
static const float PM0_D_0_0_data[] _ALIGN = {
   -0.0495049505f
};
static void PM0_collision_0()
{
   float * _RESTRICT x = PLANTA_PM0_x;
   x[0] = 0.;
}
static size_t PM0_natPreComm_0_0()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   return 0; /* 0_0 */
}
static size_t PM0_natPostComm_0_0()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   if (PLANTA_PM0_gateSignalBuffer[0])
   {
      if (x[1]-1.01f*u[0]-0.05f*u[3]+1.01f*v[0] > 0)
      {
         return 1; /* 1_0 */
      }
   }
   if (PLANTA_PM0_gateSignalBuffer[1])
   {
      if (-x[1]+1.01f*u[0]+0.05f*u[3]+1.01f*v[1] > 0)
      {
         return 2; /* 1_1 */
      }
   }
   return 0; /* 0_0 */
}
static size_t PM0_forcedComm_0_0()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   if (-x[1]+1.01f*u[0]+0.05f*u[3]-1.01f*v[0] >= 0 ||
       !PLANTA_PM0_gateSignalBuffer[0])
   {
      if (x[1]-1.01f*u[0]-0.05f*u[3]-1.01f*v[1] >= 0 ||
          !PLANTA_PM0_gateSignalBuffer[1])
      {
         return 0; /* 0_0 */
      }
   }
   if (PLANTA_PM0_gateSignalBuffer[0])
   {
      if (x[1]-1.01f*u[0]-0.05f*u[3]+1.01f*v[0] > 0)
      {
         return 1; /* 1_0 */
      }
   }
   if (PLANTA_PM0_gateSignalBuffer[1])
   {
      if (-x[1]+1.01f*u[0]+0.05f*u[3]+1.01f*v[1] > 0)
      {
         return 2; /* 1_1 */
      }
   }
   PLANTA_errorStatus =
      "Illegal transition conditions in forced commutation for topology 0_0";
   return 0; /* 0_0 */
}
static const size_t PM0_Ad_1_rowPtr[] = {
   0,2,4
};
static const size_t PM0_Ad_1_colIdx[] = {
   0,1,0,1
};
static const float PM0_Ad_1_data[] _ALIGN = {
   0.997824556f,-0.00364151573f,0.774790581f,0.843416309f
};
static const size_t PM0_Bd0_1_rowPtr[] = {
   0,3,6
};
static const size_t PM0_Bd0_1_colIdx[] = {
   0,1,3,0,1,3
};
static const float PM0_Bd0_1_data[] _ALIGN = {
   0.00199760751f,-0.00199760751f,0.00114345186f,0.001055006f,-0.001055006f,
   -0.376470849f
};
static const size_t PM0_Bd1_1_rowPtr[] = {
   0,3,6
};
static const size_t PM0_Bd1_1_colIdx[] = {
   0,1,3,0,1,3
};
static const float PM0_Bd1_1_data[] _ALIGN = {
   0.00199906356f,-0.00199906356f,0.000632324861f,0.000538694931f,
   -0.000538694931f,-0.398479102f
};
static const size_t PM0_C_0_1_rowPtr[] = {
   0,1,2,4
};
static const size_t PM0_C_0_1_colIdx[] = {
   0,0,0,1
};
static const float PM0_C_0_1_data[] _ALIGN = {
   1.f,1.f,0.0495049505f,0.99009901f
};
static const size_t PM0_D_0_1_rowPtr[] = {
   0,0,0,1
};
static const size_t PM0_D_0_1_colIdx[] = {
   3
};
static const float PM0_D_0_1_data[] _ALIGN = {
   -0.0495049505f
};
static void PM0_collision_1()
{
}
static size_t PM0_natPreComm_1_0()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   if (x[0] >= 0)
   {
      return 0; /* 0_0 */
   }
   return 1; /* 1_0 */
}
static size_t PM0_natPostComm_1_0()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   if (x[0] > 0 && PLANTA_PM0_gateSignalBuffer[1])
   {
      return 2; /* 1_1 */
   }
   return 1; /* 1_0 */
}
static size_t PM0_forcedComm_1_0()
{
   return 1;                                  /* 1_0 */
}
static size_t PM0_natPreComm_1_1()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   if (-x[0] >= 0)
   {
      return 0; /* 0_0 */
   }
   return 2; /* 1_1 */
}
static size_t PM0_natPostComm_1_1()
{
   const float * const x = PLANTA_PM0_x;
   const float * const u = PLANTA_PM0_u;
   const float * const v = PLANTA_PM0_dcsVoltageSignalBuffer;
   if (-x[0] > 0 && PLANTA_PM0_gateSignalBuffer[0])
   {
      return 1; /* 1_0 */
   }
   return 2; /* 1_1 */
}
static size_t PM0_forcedComm_1_1()
{
   return 2;                                  /* 1_1 */
}
static const size_t * const PM0_Ad_rowPtr[] = {
   PM0_Ad_0_rowPtr,PM0_Ad_1_rowPtr,PM0_Ad_1_rowPtr
};
static const size_t * const PM0_Ad_colIdx[] = {
   PM0_Ad_0_colIdx,PM0_Ad_1_colIdx,PM0_Ad_1_colIdx
};
static const float * const PLANTA_PM0_Ad_data[] = {
   PM0_Ad_0_data,PM0_Ad_1_data,PM0_Ad_1_data
};
static const size_t * const PM0_Bd0_rowPtr[] = {
   PM0_Bd0_0_rowPtr,PM0_Bd0_1_rowPtr,PM0_Bd0_1_rowPtr
};
static const size_t * const PM0_Bd0_colIdx[] = {
   PM0_Bd0_0_colIdx,PM0_Bd0_1_colIdx,PM0_Bd0_1_colIdx
};
static const float * const PLANTA_PM0_Bd0_data[] = {
   PM0_Bd0_0_data,PM0_Bd0_1_data,PM0_Bd0_1_data
};
static const size_t * const PM0_Bd1_rowPtr[] = {
   PM0_Bd1_0_rowPtr,PM0_Bd1_1_rowPtr,PM0_Bd1_1_rowPtr
};
static const size_t * const PM0_Bd1_colIdx[] = {
   PM0_Bd1_0_colIdx,PM0_Bd1_1_colIdx,PM0_Bd1_1_colIdx
};
static const float * const PLANTA_PM0_Bd1_data[] = {
   PM0_Bd1_0_data,PM0_Bd1_1_data,PM0_Bd1_1_data
};
static const size_t * const PM0_C_0_rowPtr[] = {
   PM0_C_0_0_rowPtr,PM0_C_0_1_rowPtr,PM0_C_0_1_rowPtr
};
static const size_t * const PM0_C_0_colIdx[] = {
   PM0_C_0_0_colIdx,PM0_C_0_1_colIdx,PM0_C_0_1_colIdx
};
static const float * const PLANTA_PM0_C_0_data[] = {
   PM0_C_0_0_data,PM0_C_0_1_data,PM0_C_0_1_data
};
static const size_t * const PM0_D_0_rowPtr[] = {
   PM0_D_0_0_rowPtr,PM0_D_0_1_rowPtr,PM0_D_0_1_rowPtr
};
static const size_t * const PM0_D_0_colIdx[] = {
   PM0_D_0_0_colIdx,PM0_D_0_1_colIdx,PM0_D_0_1_colIdx
};
static const float * const PLANTA_PM0_D_0_data[] = {
   PM0_D_0_0_data,PM0_D_0_1_data,PM0_D_0_1_data
};
static void (*const PM0_collision[3]) () = {
   PM0_collision_0,PM0_collision_1,PM0_collision_1
};
static size_t (*const PM0_natPreComm[3]) () = {
   PM0_natPreComm_0_0,PM0_natPreComm_1_0,PM0_natPreComm_1_1
};
static size_t (*const PM0_natPostComm[3]) () = {
   PM0_natPostComm_0_0,PM0_natPostComm_1_0,PM0_natPostComm_1_1
};
static size_t (*const PM0_forcedComm[3]) () = {
   PM0_forcedComm_0_0,PM0_forcedComm_1_0,PM0_forcedComm_1_1
};
static size_t PLANTA_PM0_conductionMasks[3]={
   0,1,1
};
static size_t PLANTA_PM0_directionMasks[3]={
   0,0,1
};
static void PLANTA_PM0_natComm()
{
   size_t oldTopo = PLANTA_PM0_topoIdx;
   size_t midTopo = PLANTA_PM0_topoIdx;
   size_t preConductionToggleMask = 0;
   size_t postConductionToggleMask = 0;
   size_t directionToggleMask = 0;
   PLANTA_PM0_topoIdx = PM0_natPreComm[PLANTA_PM0_topoIdx]();
   midTopo = PLANTA_PM0_topoIdx;
   PLANTA_PM0_topoIdx = PM0_natPostComm[PLANTA_PM0_topoIdx]();
   preConductionToggleMask = PLANTA_PM0_conductionMasks[midTopo] ^
                             PLANTA_PM0_conductionMasks[oldTopo];
   if (preConductionToggleMask)
   {
      postConductionToggleMask =
         PLANTA_PM0_conductionMasks[PLANTA_PM0_topoIdx] ^
         PLANTA_PM0_conductionMasks[midTopo];
      directionToggleMask = PLANTA_PM0_directionMasks[PLANTA_PM0_topoIdx] ^
                            PLANTA_PM0_directionMasks[oldTopo];
      if (postConductionToggleMask &
          (~preConductionToggleMask | directionToggleMask))
      {
         PM0_collision[PLANTA_PM0_topoIdx]();
      }
      else
      {
         PM0_collision[midTopo]();
      }
   }
}
static void PLANTA_PM0_forcedComm()
{
   PLANTA_PM0_topoIdx = PM0_forcedComm[PLANTA_PM0_topoIdx]();
}
static void PLANTA_PM0_dcsPostCommutationUpdate()
{
   float * const _RESTRICT u = PLANTA_PM0_u;
   const float * const _RESTRICT v = PLANTA_PM0_dcsVoltageSignalBuffer;
   const size_t cnd = PLANTA_PM0_conductionMasks[PLANTA_PM0_topoIdx];
   const size_t dir = PLANTA_PM0_directionMasks[PLANTA_PM0_topoIdx];

   u[1] =
      (cnd & 1)
      ? ((dir & 1) ? -v[1] : v[0])
      : (0.5f * (v[0] - v[1]));
}
static void PLANTA_PM0_output_0()
{
   const float * _RESTRICT C_0_data =
      _ASSUME_ALIGNED(PLANTA_PM0_C_0_data[PLANTA_PM0_topoIdx]);
   const float * _RESTRICT D_0_data =
      _ASSUME_ALIGNED(PLANTA_PM0_D_0_data[PLANTA_PM0_topoIdx]);
   const size_t meterIdx[]={
      0,3,4
   };
   float y[3] _ALIGN;
   size_t i;
   for (i = 0; i < 3; ++i)
   {
      y[i] = 0;
      {
         const size_t *rowPtr = PM0_C_0_rowPtr[PLANTA_PM0_topoIdx];
         const size_t *colIdx = PM0_C_0_colIdx[PLANTA_PM0_topoIdx];
         size_t j;
         for (j = rowPtr[i]; j < rowPtr[i+1]; ++j)
            *(y+i) += C_0_data[j]*PLANTA_PM0_x[colIdx[j]];
      }
      {
         const size_t *rowPtr = PM0_D_0_rowPtr[PLANTA_PM0_topoIdx];
         const size_t *colIdx = PM0_D_0_colIdx[PLANTA_PM0_topoIdx];
         size_t j;
         for (j = rowPtr[i]; j < rowPtr[i+1]; ++j)
            *(y+i) += D_0_data[j]*PLANTA_PM0_u[colIdx[j]];
      }
   }
   for (i = 0; i < 3; ++i)
   {
      PLANTA_PM0_y[meterIdx[i]] = y[i];
   }
}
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
PLANTA_BlockOutputs PLANTA_B;
PLANTA_ModelStates PLANTA_X _ALIGN;
const char * PLANTA_errorStatus;
const float PLANTA_sampleTime = 4e-06f;
const char * const PLANTA_checksum =
   "e27f34f3fa95a19d1b2c9081c0c78106c37794f2";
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

   /* Initialization for Delay : 'PLANTA/PWM em fatias/k' */
   PLANTA_X.k = 0.f;

   /* Initialization for Subsystem : 'PLANTA' */
   PLANTA_X.PLANTA_i1_PM0_s = 0;
   PLANTA_PM0_topoIdx = 0;
   PLANTA_X.PLANTA_PM0_x[0] = 0;
   PLANTA_X.PLANTA_PM0_x[1] = 0;
   PLANTA_PM0_x = &PLANTA_X.PLANTA_PM0_x[0];

   /* Initialization for Universal Half Bridge : 'PLANTA/Conversor/Sub-cycle average/UHB/UHB' */
   PLANTA_X.UHB[0] = 0;
   PLANTA_X.UHB[1] = 0;
   PLANTA_first = 1;
}

void PLANTA_step(void)
{
   if (PLANTA_errorStatus)
   {
      return;
   }

   /* Gain : 'PLANTA/PWM em fatias/N\/2'
    * incorporates
    *  Signal Inport : 'PLANTA/d'
    */
   PLANTA_B.N_2 = 5.f*PLANTA_U.d;

   /* Delay : 'PLANTA/PWM em fatias/k' */
   PLANTA_B.k = PLANTA_X.k;

   /* Saturation : 'PLANTA/PWM em fatias/Sat1'
    * incorporates
    *  Sum : 'PLANTA/PWM em fatias/S1'
    */
   PLANTA_B.Sat1 = PLANTA_B.N_2 - PLANTA_B.k;
   if (PLANTA_B.Sat1 > 1.f)
   {
      PLANTA_B.Sat1 = 1.f;
   }
   else if (PLANTA_B.Sat1 < 0.f)
   {
      PLANTA_B.Sat1 = 0.f;
   }

   /* Saturation : 'PLANTA/PWM em fatias/Sat2'
    * incorporates
    *  Sum : 'PLANTA/PWM em fatias/S2'
    *  Constant : 'PLANTA/PWM em fatias/N-1'
    */
   PLANTA_B.Sat2 = PLANTA_B.N_2 + PLANTA_B.k - 9.f;
   if (PLANTA_B.Sat2 > 1.f)
   {
      PLANTA_B.Sat2 = 1.f;
   }
   else if (PLANTA_B.Sat2 < 0.f)
   {
      PLANTA_B.Sat2 = 0.f;
   }

   /* Sum : 'PLANTA/PWM em fatias/S3' */
   PLANTA_B.S3 = PLANTA_B.Sat1 + PLANTA_B.Sat2;

   /* Electrical model */


   /* Electrical model input */
   /* Voltage Source DC : 'PLANTA/Vin 30 V' */
   PLANTA_PM0_u[0]=30.f;
   /* End of electrical model input */
   if (!PLANTA_first)
   {
      memcpy(PLANTA_PM0_prevX,PLANTA_PM0_x,2*sizeof(float));
      PLANTA_PM0_update(PLANTA_PM0_Ad_data[PLANTA_PM0_topoIdx],
                        PLANTA_PM0_Bd0_data[PLANTA_PM0_topoIdx],
                        PLANTA_PM0_Bd1_data[PLANTA_PM0_topoIdx],PLANTA_PM0_x);
   }
   PLANTA_PM0_y[1] = 1.f*PLANTA_PM0_u[0];
   /* End of electrical model output */
   /* Universal Half Bridge : 'PLANTA/Conversor/Sub-cycle average/UHB/UHB' */
   PLANTA_B.UHB_i2[0] = (((0.f) - (0.f))*(PLANTA_PM0_y[1]));
   PLANTA_B.UHB_i2[1] = (((PLANTA_B.S3) - (1.f))*(PLANTA_PM0_y[1]));

   /* Electrical model input */
   /* Current Source (Controlled) : 'PLANTA/Carga extra'
    * incorporates
    *  Signal Inport : 'PLANTA/i_extra'
    */
   PLANTA_PM0_u[3]=PLANTA_U.i_extra;
   /* End of electrical model input */


   /* Commutation */
   PLANTA_PM0_dcsVoltageSignalBuffer[0] = PLANTA_B.UHB_i2[0];
   PLANTA_PM0_dcsVoltageSignalBuffer[1] = PLANTA_B.UHB_i2[1];
   PLANTA_PM0_natComm();
   PLANTA_PM0_gateSignalBuffer[0] = 0.f;
   PLANTA_PM0_gateSignalBuffer[1] = 1.f;
   PLANTA_PM0_forcedComm();
   PLANTA_PM0_dcsPostCommutationUpdate();

   /* Electrical model output */
   PLANTA_PM0_output_0();
   /* End of electrical model output */

   /* End of electrical model */
   /* Sum : 'PLANTA/PWM em fatias/S4'
    * incorporates
    *  Constant : 'PLANTA/PWM em fatias/Um'
    */
   PLANTA_B.S4 = PLANTA_B.k + 1.f;

   /* Universal Half Bridge : 'PLANTA/Conversor/Sub-cycle average/UHB/UHB' */
   PLANTA_B.UHB = -PLANTA_PM0_y[0];
   if (PLANTA_B.UHB < 0.f)
   {
      PLANTA_B.UHB = 0.f;
   }

   /* Universal Half Bridge : 'PLANTA/Conversor/Sub-cycle average/UHB/UHB' */
   PLANTA_B.UHB_i1 = PLANTA_PM0_y[0];
   if (PLANTA_B.UHB_i1 < 0.f)
   {
      PLANTA_B.UHB_i1 = 0.f;
   }

   /* Global output signals */
   PLANTA_Y.iL = PLANTA_PM0_y[3];
   PLANTA_Y.vo = PLANTA_PM0_y[4];

   PLANTA_first = 0;
   if (PLANTA_errorStatus)
   {
      return;
   }

   /* Update for Delay : 'PLANTA/PWM em fatias/k'
    * incorporates
    *  Signal Switch : 'PLANTA/PWM em fatias/Volta a 0'
    *  Constant : 'PLANTA/PWM em fatias/Zero'
    */
   PLANTA_X.k = (PLANTA_B.S4 >= 9.5f) ? 0.f : PLANTA_B.S4;

   /* Update for Subsystem : 'PLANTA' */


   /* Electrical model input */
   /* Universal Half Bridge : 'PLANTA/Conversor/Sub-cycle average/UHB/UHB' */
   PLANTA_PM0_u[2]=
      ((PLANTA_B.UHB)*
    ((0.5f *
      ((0.f) +
    (PLANTA_X.UHB[0]))) -
    (0.f)) + (PLANTA_B.UHB_i1)*
    ((0.5f * ((PLANTA_B.S3) + (PLANTA_X.UHB[1]))) - (1.f)));
   /* End of electrical model input */
   memcpy(PLANTA_PM0_prevU,PLANTA_PM0_u,4*sizeof(float));

   /* Update for Universal Half Bridge : 'PLANTA/Conversor/Sub-cycle average/UHB/UHB' */
   PLANTA_X.UHB[0] = 0.f;
   PLANTA_X.UHB[1] = PLANTA_B.S3;
}

void PLANTA_terminate(void)
{
}
