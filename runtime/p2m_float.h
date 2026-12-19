/*
 * p2m_float.h - "double" vira "float" (opcao forcar_float): o FPU do Cortex-M4 so faz
 * float; em double cada conta vira uma chamada de software, dezenas de vezes mais lenta.
 *
 * Incluido antes do codigo dos C-Scripts: os lidos do .plecs (p2m_cscript.h) e os que o
 * PLECS Coder gera para os de dentro do subsistema. As bibliotecas entram primeiro: depois
 * dos #define abaixo, as declaracoes delas com double ficariam erradas.
 */
#ifndef P2M_FLOAT_H
#define P2M_FLOAT_H

#include <float.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

#endif /* P2M_FLOAT_H */
