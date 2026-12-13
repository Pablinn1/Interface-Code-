/*
 * p2m_cscript.h - reimplementacao das macros do C-Script do PLECS para rodar
 * o codigo do bloco num microcontrolador, sem o PLECS.
 *
 * Incluido apenas por cscript_user.c (gerado). Independente de familia de MCU.
 */
#ifndef P2M_CSCRIPT_H
#define P2M_CSCRIPT_H

#include <math.h>
#include <stdint.h>
#include <stdbool.h>
#include <float.h>
#include "p2m_config.h"

/* ---- dados do bloco (definidos em cscript_user.c) ---------------------- */
extern float p2m_u[];                 /* entradas, todos os terminais em sequencia */
extern float p2m_y[];                 /* saidas, idem                              */
extern float p2m_x[];                 /* estados discretos                         */
extern float p2m_time;                /* tempo desde a partida [s]                 */
extern const int p2m_in_off[];        /* offset de cada terminal de entrada        */
extern const int p2m_in_w[];          /* largura de cada terminal de entrada       */
extern const int p2m_out_off[];
extern const int p2m_out_w[];
extern const float * const p2m_param[];
extern const int p2m_param_n[];
void p2m_fault(const char *msg);

/* ---- sinais ------------------------------------------------------------- */
#define InputSignal(t, i)    (p2m_u[p2m_in_off[(t)] + (i)])
#define OutputSignal(t, i)   (p2m_y[p2m_out_off[(t)] + (i)])
#define Input(i)             (p2m_u[(i)])
#define Output(i)            (p2m_y[(i)])
#define NumInputTerminals    P2M_NUM_IN_TERMINALS
#define NumOutputTerminals   P2M_NUM_OUT_TERMINALS
#define NumInputSignals(t)   (p2m_in_w[(t)])
#define NumOutputSignals(t)  (p2m_out_w[(t)])
#define NumInputs            (p2m_in_w[0])
#define NumOutputs           (p2m_out_w[0])

/* ---- estados ------------------------------------------------------------ */
#define DiscState(i)         (p2m_x[(i)])
#define NumDiscStates        P2M_NUM_DISC_STATES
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
#define NumParameters        P2M_NUM_PARAMS
#define ParamRealData(p, i)  (p2m_param[(p)][(i)])
#define ParamNumElements(p)  (p2m_param_n[(p)])
#define ParamNumDims(p)      2
#define ParamDim(p, d)       ((d) == 0 ? 1 : p2m_param_n[(p)])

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
