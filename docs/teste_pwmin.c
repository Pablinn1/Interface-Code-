/* Modelo do timer em modo "PWM input" para testar runtime/p2m_pwmin.h no PC (teste_pwmin.py).
 * Cada leitura de registrador faz o tempo andar, entao as bordas do PWM caem tambem no meio da
 * leitura. O timer ve a borda 11 contagens depois do pino (filtro de 8 + sincronismo). */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <math.h>

typedef long long ll;
enum { r_CR1, r_SMCR, r_SR, r_EGR, r_CCMR1, r_CCER, r_CNT, r_PSC, r_ARR, r_CCR1, r_CCR2, r_OLD, r_N };
typedef struct { uint32_t R[r_N]; } TIM_TypeDef;
typedef struct { uint32_t I[1]; } GPIO_TypeDef;
static int rd(int i);
#define CR1   R[rd(r_CR1)]
#define SMCR  R[rd(r_SMCR)]
#define SR    R[rd(r_SR)]
#define EGR   R[rd(r_EGR)]
#define CCMR1 R[rd(r_CCMR1)]
#define CCER  R[rd(r_CCER)]
#define CNT   R[rd(r_CNT)]
#define PSC   R[rd(r_PSC)]
#define ARR   R[rd(r_ARR)]
#define CCR1  R[rd(r_CCR1)]
#define CCR2  R[rd(r_CCR2)]
#define IDR   I[rd(-1) * 0]
#define TIM_CR1_CEN 1u
#define TIM_CR1_URS 4u
#define TIM_EGR_UG 1u
#define TIM_SR_UIF 1u
#define TIM_SR_CC1IF 2u
#define TIM_SR_CC2IF 4u
#define TIM_SR_CC1OF 0x200u
#define TIM_SR_CC2OF 0x400u
#define P2M_PWMIN_NONE 0xFFu
typedef struct { TIM_TypeDef *tim; uint8_t ch; GPIO_TypeDef *port; uint8_t pin, af, pull, invert, vary, u_duty, u_freq;
                 uint16_t psc; uint32_t top, step; float clk; } p2m_pwmin_t;

static TIM_TypeDef T; static GPIO_TypeDef G;
static float p2m_u[2];
#ifndef CH
#define CH 1
#endif
#ifndef TOP
#define TOP 52500u
#endif
#ifndef STEP
#define STEP 3360u
#endif
#ifndef PER
#define PER 3360
#endif
#ifdef FVAR
#define VARY 1
#else
#define VARY 0
#endif
#ifndef INV
#define INV 0
#endif
static const p2m_pwmin_t p2m_pwmin[] = {{&T, CH, &G, 0, 0, 0, INV, VARY, 0, 1, 0, TOP, STEP, 84.0e6f}};
#define P2M_NUM_PWMIN 1
#define P2M_PWMIN_LAG 0u                 /* no modelo o contador zera na propria borda */
#define PWMIN_CLEAR(t, f) ((t)->SR &= ~(f))
static void run(ll dt);
#define PWMIN_WAIT() run(18)
static void tim_clock_enable(TIM_TypeDef *t) { (void)t; }
static void pwmin_pin(const p2m_pwmin_t *p) { (void)p; }
#include "p2m_pwmin.h"

static double rnd(void) { return rand() / (RAND_MAX + 1.0); }

/* ---- PWM: um registro por periodo */
#define H 1024
static ll now, t0;                       /* agora; ultima vez que o contador zerou */
static struct { ll a, b; double d; } hist[H];
static int nh; static double duty = 0.4, per = PER;
static int left_, pin_, kind;             /* kind 0: frequencia fixa; 1: frequencia varia */
static struct { ll t; int lv; } pend[8]; static int np;   /* bordas a caminho do timer */
static ll next_t; static int next_lv;                     /* proxima borda do pino (-1: so o fim do periodo) */
static struct { ll t; int lv; } ev[4]; static int ne, ie; /* bordas do periodo */
static ll per_a, per_b;
static int jump_ = 300; static ll settle;               /* depois de um salto, alguns periodos para aprender */

static void new_period(void)
{
    if (left_-- <= 0) {
        double r = rnd();
        duty = r < 0.2 ? 0.0 : r < 0.4 ? 1.0 : 0.02 + 0.96 * rnd();
        left_ = 1 + (int)(12 * rnd());
#ifdef STEADY
        duty = 0.02 + 0.96 * rnd(); left_ = 60;
#endif
    }
    if (kind && duty > 0 && duty < 1) { per *= 0.98 + 0.04 * rnd(); if (per < 0.4 * PER) per = 0.4 * PER; if (per > 2.5 * PER) per = 2.5 * PER; }
#ifdef JUMP                              /* saltos grandes de frequencia, em qualquer sentido */
    if (jump_-- <= 0) {
        static const double m[] = {1, 12, 0.25, 3, 6};
        per = PER * m[(int)(5 * rnd())]; jump_ = 100 + (int)(200 * rnd()); settle = per_b + 10 * (ll)(per + STEP);
    }
#endif
    ne = ie = 0;
#ifdef CENTER                            /* triangular: o duty novo entra no vale e tambem no pico */
    static int half; static ll whole;
    if (!half) whole = (ll)(per + rnd());
    ll on = (ll)(duty * whole + 0.5) / 2;                    /* metade do pulso em cada meio periodo */
    per_a = per_b; per_b = per_a + (half ? whole - whole / 2 : whole / 2);
    if (on > per_b - per_a) on = per_b - per_a;
    ev[ne].t = per_a; ev[ne++].lv = half ? duty >= 1 : duty > 0;
    ev[ne].t = half ? per_b - on : per_a + on; ev[ne++].lv = half ? duty > 0 : duty >= 1;
    half = !half;
#else                                    /* dente: ligado no comeco */
    ll n = (ll)(per + rnd()), on = (ll)(duty * n + 0.5);
    per_a = per_b; per_b = per_a + n;
    ev[ne].t = per_a; ev[ne++].lv = duty > 0;
    ev[ne].t = per_a + on; ev[ne++].lv = duty >= 1;
#endif
    ev[ne].t = per_b; ev[ne++].lv = -1;
    nh++; hist[nh % H].a = per_a; hist[nh % H].b = per_b; hist[nh % H].d = duty;
}
static void edge_next(void)              /* prepara a proxima borda */
{
    if (ie >= ne) new_period();
    next_t = ev[ie].t; next_lv = ev[ie++].lv;
}
static void set(uint32_t f, uint32_t of) { if (T.R[r_SR] & f) T.R[r_SR] |= of; T.R[r_SR] |= f; }
static void wrap(void) { while (now - t0 > (ll)TOP) { t0 += (ll)TOP + 1; T.R[r_SR] |= TIM_SR_UIF; } }
static void timer_edge(int lv)
{
    wrap();
    uint32_t c = (uint32_t)(now - t0);
    if (lv) { T.R[CH == 1 ? r_CCR1 : r_CCR2] = c; set(CH == 1 ? TIM_SR_CC1IF : TIM_SR_CC2IF, CH == 1 ? TIM_SR_CC1OF : TIM_SR_CC2OF); t0 = now; }
    else    { T.R[CH == 1 ? r_CCR2 : r_CCR1] = c; set(CH == 1 ? TIM_SR_CC2IF : TIM_SR_CC1IF, CH == 1 ? TIM_SR_CC2OF : TIM_SR_CC1OF); }
}
static void run(ll dt)
{
    ll end = now + dt;
    for (;;) {
        ll tp = np ? pend[0].t : (ll)4e18;
        if (tp > end && next_t > end) break;
        if (tp <= next_t) {
            now = tp; timer_edge(pend[0].lv);
            for (int i = 1; i < np; i++) pend[i - 1] = pend[i];
            np--;
        } else {
            now = next_t;
            if (next_lv >= 0 && next_lv != pin_) { pin_ = next_lv; pend[np].t = now + 11; pend[np++].lv = pin_; }
            edge_next();
        }
    }
    now = end; wrap();
    T.R[r_CNT] = (uint32_t)(now - t0); G.I[0] = (uint32_t)(pin_ ^ INV);
}
static int rd(int i)
{
    if (now) run(1 + (ll)(5 * rnd()));
    if (now && (i == r_CCR1 || i == r_CCR2)) {       /* como no timer de verdade (visto na F401): ler o CCR */
        T.R[r_OLD] = T.R[i];                         /* apaga o aviso, ate o de uma captura que chega junto */
        run(2);                                      /* e que ainda nao aparece no valor lido */
        T.R[r_SR] &= ~(i == r_CCR1 ? TIM_SR_CC1IF : TIM_SR_CC2IF);
        return r_OLD;
    }
    return i < 0 ? 0 : i;
}

int main(void)
{
    ll bad = 0, n, next = 0; double worst = 0; int k, ready = 0; float badv = 0;
#ifdef FVAR
    kind = 1;
#endif
    srand(SEED);
    edge_next();
    pwmin_init();
    T.R[r_SR] = 0; now = 1; next = 200 * (ll)PER;
    for (n = 0; n < NIT; n++) {
        run(next - now);
        ll at = now;
        next += STEP;
        pwmin_read();
#ifdef INGENUO                           /* sem os cuidados: so divide os dois registradores */
        ready = 1; p2m_u[0] = (float)T.R[CH == 1 ? r_CCR2 : r_CCR1] / (float)(T.R[CH == 1 ? r_CCR1 : r_CCR2] + 1u); if (p2m_u[0] > 1) p2m_u[0] = 1;
#endif
        if (!ready) {                            /* ao ligar: os primeiros periodos sao para aprender */
            ready = pwmin_st[0].avg16 != 0u; settle = at + 10 * (ll)(per + STEP);
            continue;
        }
        if (at < settle) continue;       /* saltos de frequencia: idem */
        /* o valor lido tem de ser o duty de um dos ultimos periodos ou, na triangular, a media de
         * dois meios periodos vizinhos (cada pulso junta o fim de um periodo com o comeco do outro) */
        double v = p2m_u[0], tol = kind ? 0.10 : 3.0 / per > 0.002 ? 3.0 / per : 0.002, age = -1;
        for (k = nh; k > nh - H + 2 && k > 0; k--) {
            if (hist[k % H].a > now) continue;
            age = (double)(at - hist[k % H].b); if (age < 0) age = 0;
            if (age > 1.3 * per * (kind ? 1.6 : 1.0) + 3.0 * STEP + 2 * per) { k = 0; break; }
            if (fabs(v - hist[k % H].d) <= tol) break;
#ifdef CENTER
            if (fabs(v - 0.5 * (hist[k % H].d + hist[(k - 1) % H].d)) <= tol) break;
#endif
        }
        if (k <= 0 || k <= nh - H + 2) { bad++; badv = (float)v; }
        else if (age > worst) worst = age;
        if (!(v >= 0 && v <= 1)) bad++;
    }
    printf("%-22s leituras %lld  valores errados %lld  idade maxima %.1f us (PWM %.0f us, tarefa %.0f us)%s\n", NAME, n, bad, worst / 84.0,
           PER / 84.0, STEP / 84.0, bad ? " <" : "");
    (void)badv;
    return 0;
}
