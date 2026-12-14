/*
 * p2m_cscript.h - reimplementacao das macros do C-Script do PLECS para rodar
 * o codigo do bloco num microcontrolador, sem o PLECS.
 *
 * Incluido pelos cscript_<k>.c (gerados). Independente de familia de MCU.
 */
#ifndef P2M_CSCRIPT_H
#define P2M_CSCRIPT_H

#include <math.h>
#include <stdint.h>
#include <stdbool.h>
#include <float.h>
#include "p2m_config.h"

#define P2M_UNUSED __attribute__((unused))   /* tabelas que o C-Script pode nao usar */

/* ---- dados do bloco ------------------------------------------------------
 * Cada C-Script vira um arquivo cscript_<k>.c que, ANTES de incluir este
 * header, define CS_U / CS_Y (onde ficam suas entradas e saidas nos vetores
 * globais), CS_NUM_* e as tabelas estaticas cs_x, cs_in_off, cs_param...
 * Assim varios C-Scripts convivem no mesmo firmware.
 */
extern float p2m_u[];                 /* entradas de todos os blocos  */
extern float p2m_y[];                 /* saidas de todos os blocos    */
extern float p2m_time;                /* tempo desde a partida [s]    */
void p2m_fault(const char *msg);

/* ---- sinais ------------------------------------------------------------- */
#define InputSignal(t, i)    (CS_U[cs_in_off[(t)] + (i)])
#define OutputSignal(t, i)   (CS_Y[cs_out_off[(t)] + (i)])
#define Input(i)             (CS_U[(i)])
#define Output(i)            (CS_Y[(i)])
#define NumInputTerminals    CS_NUM_IN_TERMINALS
#define NumOutputTerminals   CS_NUM_OUT_TERMINALS
#define NumInputSignals(t)   (cs_in_w[(t)])
#define NumOutputSignals(t)  (cs_out_w[(t)])
#define NumInputs            (cs_in_w[0])
#define NumOutputs           (cs_out_w[0])

/* ---- estados ------------------------------------------------------------ */
#define DiscState(i)         (cs_x[(i)])
#define NumDiscStates        CS_NUM_DISC_STATES
#define NumContStates        0
#define NumZCSignals         0

/* ---- tempo / amostragem -------------------------------------------------- */
#define CurrentTime          (p2m_time)
#define IsMajorStep          1
#define IsRefineStep         0
#define NumSampleTimes       1
#define IsSampleHit(i)       1
#define SampleTimePeriod(i)  ((float)P2M_TS)
#define SampleTimeOffset(i)  (0.0f)

/* ---- parametros (avaliados na geracao do codigo) ------------------------ */
#define NumParameters        CS_NUM_PARAMS
#define ParamRealData(p, i)  (cs_param[(p)][(i)])
#define ParamNumElements(p)  (cs_param_n[(p)])
#define ParamNumDims(p)      2
#define ParamDim(p, d)       ((d) == 0 ? 1 : cs_param_n[(p)])

/* ---- mensagens ------------------------------------------------------------ */
#define SetErrorMessage(s)   p2m_fault(s)
#define SetWarningMessage(s) ((void)0)

/* ---- precisao: o FPU do Cortex-M4 so faz float ------------------------- */
#if P2M_FORCE_FLOAT
#define double float
#define sin   sinf
#define cos   cosf
#define tan   tanf
#define asin  asinf
#define acos  acosf
#define atan  atanf
#define atan2 atan2f
#define sinh  sinhf
#define cosh  coshf
#define tanh  tanhf
#define exp   expf
#define log   logf
#define log10 log10f
#define pow   powf
#define sqrt  sqrtf
#define fabs  fabsf
#define floor floorf
#define ceil  ceilf
#define fmod  fmodf
#define round roundf
#define fmin  fminf
#define fmax  fmaxf
#endif

#endif /* P2M_CSCRIPT_H */
