/*
 * teste_pwmvar.c - confere no PC a troca de frequencia, duty e fase do PWM (runtime/p2m_pwmvar.h).
 * Compilado e rodado por teste_pwmvar.py, que extrai outputs_write/off/on do p2m_main.c de verdade.
 *
 * O timer e um modelo contagem a contagem, escrito pelo manual (RM0368, cap. 12: contagem triangular
 * e para cima, preload de ARR e CCRx, UDIS, toggle e PWM modo 1). Cada acesso do firmware ao timer faz
 * passar de 0 a 11 contagens, entao a atualizacao do timer cai em qualquer ponto entre as escritas.
 * Confere: 1 troca de nivel por volta em cada perna, fase e periodo em regime, e cada periodo do PWM
 * com o duty entre o valor velho e o novo. Com -DNO_UDIS (sem a trava) TEM de dar erro.
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <stdint.h>
typedef struct { volatile uint32_t CR1, EGR, CCMR1, CCMR2, ARR, CCR1, CCR2, CCR3, CCR4, BDTR; } TIM_TypeDef;
typedef struct { volatile uint32_t BSRR; } GPIO_TypeDef;
#define TIM_CR1_CEN 1u
#define TIM_CR1_UDIS 2u
#define TIM_CR1_CMS 0x60u
#define TIM_EGR_UG 1u
#define __DSB() ((void)0)
static TIM_TypeDef T1; static GPIO_TypeDef GP;
typedef struct { TIM_TypeDef *tim; uint8_t ch; GPIO_TypeDef *port; uint8_t pin, af, y_index; float vmin, vmax; } p2m_pwm_t;
typedef struct { TIM_TypeDef *tim; uint8_t y_index, sub; uint32_t arr0; float clk, fmin, fmax; } p2m_fvar_t;
typedef struct { GPIO_TypeDef *port; uint8_t pin, y_index; float threshold; } p2m_dout_t;
static float p2m_y[8];
#define CLK 84000000.0f
#ifdef PHASE
#define P2M_NUM_PWM 3
#define F0 100000.0f
static const p2m_pwm_t p2m_pwm_[3] = {{&T1,1,&GP,0,0,0,0,180},{&T1,2,&GP,1,0,1,0,180},{&T1,3,&GP,2,0,2,0,180}};
static const p2m_fvar_t p2m_fvar_[1] = {{&T1,3,1,419u,CLK/2,50000.0f,200000.0f}};
#else
#define P2M_NUM_PWM 2
static const p2m_pwm_t p2m_pwm_[2] = {{&T1,1,&GP,0,0,0,0,1},{&T1,2,&GP,1,0,1,0,1}};
#ifdef CENTER
static const p2m_fvar_t p2m_fvar_[1] = {{&T1,3,0,420u,CLK/2,50000.0f,200000.0f}};
#else
static const p2m_fvar_t p2m_fvar_[1] = {{&T1,3,1,839u,CLK,50000.0f,200000.0f}};
#endif
#endif
#define P2M_NUM_DOUT 0
#define P2M_NUM_PWMN 0
#define P2M_NUM_FVAR 1
static const p2m_dout_t p2m_dout[1];
static void pin_low(GPIO_TypeDef *p, uint32_t n) {}
static void pin_pwm(const p2m_pwm_t *o) {}

/* ------------------------------------------------ timer */
static uint32_t cnt, dir, a_arr, a_ccr[4]; static int ref[4]; static double now;
static double rise[4], fall[4], prise[4], lastper[4]; static long turns; static int tog[4];
static long err_tog, uevs; static int checking;
static double per_start, high[4], lastduty[4], lastT;
static long bad_duty; static double dlo[4], dhi[4];
static uint32_t ocm(int c) { uint32_t r = c < 2 ? T1.CCMR1 : T1.CCMR2; return (r >> (8 * (c & 1) + 4)) & 7u; }
static void load(void) { int c; a_arr = T1.ARR; for (c = 0; c < 4; c++) a_ccr[c] = (&T1.CCR1)[c]; uevs++; }
static void setref(int c, int v) {
    if (v && !ref[c]) { prise[c] = rise[c]; rise[c] = now; lastper[c] = now - prise[c]; }
    if (!v && ref[c]) fall[c] = now;
    ref[c] = v;
}
static void compare(void) {
    int c;
    for (c = 0; c < 4; c++) {
        uint32_t m = ocm(c);
        if (m == 4u) setref(c, 0);
        else if (m == 3u) { if (cnt == a_ccr[c]) { setref(c, !ref[c]); tog[c]++; } }
        else if (m == 6u) setref(c, dir ? cnt <= a_ccr[c] && a_ccr[c] > 0 : cnt < a_ccr[c]);
    }
}
static void turn_end(void) {
    int c; turns++;
    for (c = 0; c < P2M_NUM_PWM; c++) { if (ocm(c) == 3u && checking && tog[c] != 1) err_tog++; tog[c] = 0; }
}
static void period_end(void) {
    int c; lastT = now - per_start;
    for (c = 0; c < P2M_NUM_PWM; c++) {
        lastduty[c] = high[c] / lastT;
        if (checking && ocm(c) == 6u && (lastduty[c] < dlo[c] - 0.004 || lastduty[c] > dhi[c] + 0.004)) bad_duty++;
        high[c] = 0;
    }
    per_start = now;
}
static void ticks(int n) {
    int c;
    if (T1.EGR & 1u) { T1.EGR = 0; cnt = 0; dir = 0; if (!(T1.CR1 & 2u)) load(); compare(); }
    while (n--) {
        if (!(T1.CR1 & 1u)) { now += 1; continue; }
        for (c = 0; c < 4; c++) if (ref[c]) high[c] += 1;
        now += 1;
        if (T1.CR1 & TIM_CR1_CMS) {
            if (!dir) { if (cnt + 1u >= a_arr) { if (!(T1.CR1 & 2u)) load(); cnt = a_arr; dir = 1; } else cnt++; }
            else { if (cnt <= 1u) { cnt = 0; dir = 0; if (!(T1.CR1 & 2u)) load(); period_end(); } else cnt--; }
        } else if (cnt >= a_arr) { cnt = 0; turn_end(); if (!(T1.CR1 & 2u)) load(); period_end(); }
        else cnt++;
        compare();
    }
}
static int nmax = 12;
static TIM_TypeDef *tk(void) { ticks(rand() % nmax); return &T1; }
static volatile uint32_t *tim_ccr(TIM_TypeDef *t, uint32_t ch) { ticks(rand() % nmax); return &t->CCR1 + (ch - 1u); }
/* cada acesso do firmware ao timer ou as tabelas faz o tempo andar: intercala escrita e contagem */
#ifdef PHASE
#define P2M_PHASE_TIM (tk())
#endif
#define p2m_fvar (tk(), p2m_fvar_)
#define p2m_pwm (p2m_pwm_)
#include "p2m_pwmvar.h"
#ifdef NO_UDIS
#undef PWMVAR_BEGIN
#define PWMVAR_BEGIN() FVAR_WRITE()
#endif
#include "fw_part.inc"

#define STR2(x) #x
#define STR(x) STR2(x)
#define NAME STR(NAMEID)
static double rnd(void) { return rand() / (double)RAND_MAX; }
int main(void)
{
    long it, bad_ph = 0, bad_f = 0; int c; double maxeph = 0, maxef = 0;
    srand(7);
#ifdef PHASE
    T1.CR1 = 0x80;
#else
    T1.CCMR1 = 0x6868;
#ifdef CENTER
    T1.CR1 = 0xA0;
#else
    T1.CR1 = 0x80;
#endif
#endif
    T1.ARR = p2m_fvar_[0].arr0;
#ifndef PHASE
    T1.EGR = 1; ticks(1);
#endif
    PHASE_RESET();
    T1.CR1 |= 1u;
    ticks(5000);
    outputs_on();
#ifndef PHASE
    for (c = 0; c < 2; c++) dlo[c] = dhi[c] = 0;
#endif
    ticks(5000); checking = 1;
    for (it = 0; it < NIT; it++) {
        float f = (float)(50000 + 150000 * rnd());
        int steady = (it % 20) == 0;
        p2m_y[3] = it % 97 == 5 ? -1e9f : it % 89 == 5 ? 1e30f : f;
        if (p2m_y[3] < 50000.0f) f = 50000.0f; else if (p2m_y[3] > 200000.0f) f = 200000.0f;
#ifdef PHASE
        p2m_y[0] = (float)(400 * rnd() - 200); p2m_y[1] = (float)(p2m_y[0] + 180 * rnd() - (it % 3 == 0 ? 90 : 0));
        p2m_y[2] = it % 53 == 0 ? p2m_y[0] + 5000.0f : (float)(p2m_y[0] + 90 * rnd());
#else
        for (c = 0; c < 2; c++) { double d = it % 31 == 0 ? (c ? 1.0 : 0.0) : rnd();
            double old = p2m_y[c]; p2m_y[c] = (float)d; dlo[c] = old < d ? old : d; dhi[c] = old > d ? old : d; }
#endif
        outputs_write();
        ticks(steady ? 9000 : 1 + rand() % 2500);
#ifndef PHASE
        if (!steady) ticks(4000);          /* duty: cada periodo so pode misturar o valor velho e o novo */
#endif
        if (steady) {
            double N = (PHASEN) / (double)f; N = floor(N + 0.5);
            double T = lastper[0] > 0 ? lastper[0] : 0, Tid = CLK / f;
#ifdef PHASE
            double mn = p2m_y[0]; if (p2m_y[1] < mn) mn = p2m_y[1]; if (p2m_y[2] < mn) mn = p2m_y[2];
            double want[3], base = 1e9, got;
            for (c = 0; c < 3; c++) { want[c] = p2m_y[c] - mn; if (want[c] > 180.0 * (N - 2) / N) want[c] = 180.0 * (N - 2) / N; }
            for (c = 1; c < 3; c++) {
                got = fmod((rise[c] - rise[0]) / T * 360.0 + 720.0 + 180.0, 360.0) - 180.0;
                { double e = got - (want[c] - want[0]); while (e > 180) e -= 360; while (e < -180) e += 360;
                  e = fabs(e); if (e > maxeph) maxeph = e; if (e > 180.0 / N + 0.01) bad_ph++; }
            }
#endif
            T = lastT;
#ifdef PHASE
            T = lastper[0];
#endif
            { double e = fabs(T - Tid); if (e > maxef) maxef = e; if (e > 1.01) bad_f++; }
        }
        if (it % 5000 == 4999) { checking = 0; outputs_off(); ticks(rand() % 3000); outputs_on();
            p2m_y[0] = p2m_y[1] = p2m_y[2] = 0; ticks(6000); for (c = 0; c < 4; c++) tog[c] = 0, high[c] = 0;
            ticks(2500); for (c = 0; c < 2; c++) dlo[c] = dhi[c] = 0;
#ifdef PHASE
            /* alinha a contagem de trocas ao inicio de uma volta */
            while (cnt != 0) ticks(1);
            for (c = 0; c < 4; c++) tog[c] = 0;
#else
            ticks(3000);
#endif
            checking = 1; }
    }
    printf("%-18s escritas %ld  voltas %ld  trocas erradas %ld  fases erradas %ld (max %.3f graus)  periodos errados %ld (max %.2f contagem)  duties errados %ld\n",
        NAME, (long)NIT, turns, err_tog, bad_ph, maxeph, bad_f, maxef, bad_duty);
    return 0;
}
