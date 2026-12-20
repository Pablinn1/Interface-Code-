/*
 * p2m_pwmvar.h - frequencia e fase do PWM vindas do codigo dos blocos.
 *
 * Incluido por p2m_main.c das duas familias (os timers do F1 e do F4 sao iguais nisto).
 * Num projeto que nao usa nenhuma das duas, as macros do fim viram nada e o firmware fica
 * igual ao de antes.
 *
 * Troca sem defeito: o periodo (ARR) e os instantes de comutacao (CCRx) tem preload e so
 * entram no evento de atualizacao do timer. Entre PWMVAR_BEGIN e PWMVAR_END esse evento
 * fica desligado (UDIS); assim o timer nunca pega o periodo novo com um CCR antigo, o que
 * daria um pulso errado e, nas saidas com fase, uma troca de nivel perdida (a perna ficaria
 * invertida). Se o evento cair bem nesse intervalo, os valores entram no evento seguinte.
 *
 * Fase (P2M_PHASE_TIM): o timer conta 0..ARR em meio periodo do PWM e cada canal, em modo
 * toggle, troca de nivel uma vez por volta, quando CNT = CCR: onda de 50 % atrasada de CCR
 * contagens. CCR fica entre 1 e ARR, entao ha sempre exatamente uma troca por volta. O codigo
 * da a fase em graus; vale a diferenca para a menor delas, de 0 a 180 (acima disso, 180
 * menos 2 contagens). Com saida complementar, o tempo morto e o break sao os do TIM1.
 */
#ifndef P2M_PWMVAR_H
#define P2M_PWMVAR_H

#ifdef P2M_PHASE_TIM

#define IS_PHASE(o) ((o)->tim == P2M_PHASE_TIM)

/* modo dos canais com fase: 4 = forca nivel 0, 3 = toggle (sempre com preload do CCR) */
static void phase_mode(uint32_t ocm)
{
    for (int k = 0; k < P2M_NUM_PWM; k++) {
        if (!IS_PHASE(&p2m_pwm[k])) continue;
        uint32_t c = p2m_pwm[k].ch - 1u, sh = 8u * (c & 1u);
        volatile uint32_t *r = (c < 2u) ? &P2M_PHASE_TIM->CCMR1 : &P2M_PHASE_TIM->CCMR2;
        *r = (*r & ~(0xFFu << sh)) | (((ocm << 4) | (1u << 3)) << sh);
    }
}

/* Timer parado, todas as pernas em 0 e em fase (CCR = 1). Feito ao ligar a placa e a cada
 * vez que ela arma: o nivel de cada perna depende de quantas trocas ja houve, e aqui todas
 * recomecam juntas. */
static void phase_reset(void)
{
    P2M_PHASE_TIM->CR1 &= ~(TIM_CR1_CEN | TIM_CR1_UDIS);
    phase_mode(4u);
    for (int k = 0; k < P2M_NUM_PWM; k++)
        if (IS_PHASE(&p2m_pwm[k])) *tim_ccr(p2m_pwm[k].tim, p2m_pwm[k].ch) = 1u;
    P2M_PHASE_TIM->EGR = TIM_EGR_UG;             /* CNT = 0; ARR e CCR valem ja */
    __DSB();
    phase_mode(3u);
}

/* fases em graus -> instante da troca de nivel de cada perna (com o ARR ja atualizado) */
static void phase_write(void)
{
    float ref = 3.4e38f;
    for (int k = 0; k < P2M_NUM_PWM; k++)
        if (IS_PHASE(&p2m_pwm[k]) && p2m_y[p2m_pwm[k].y_index] < ref) ref = p2m_y[p2m_pwm[k].y_index];
    float arr = (float)P2M_PHASE_TIM->ARR, per_deg = (arr + 1.0f) * (1.0f / 180.0f);
    for (int k = 0; k < P2M_NUM_PWM; k++) {
        const p2m_pwm_t *o = &p2m_pwm[k];
        if (!IS_PHASE(o)) continue;
        float d = (p2m_y[o->y_index] - ref) * per_deg;
        if (!(d < arr - 1.0f)) d = arr - 1.0f;   /* 180 graus (menos 2 contagens) e o maximo */
        *tim_ccr(o->tim, o->ch) = 1u + (uint32_t)(d + 0.5f);
    }
}

#define PHASE_RESET()  phase_reset()
#define PHASE_START()  (P2M_PHASE_TIM->CR1 |= TIM_CR1_CEN)
#define PHASE_WRITE()  phase_write()
#define PHASE_HOLD()   (P2M_PHASE_TIM->CR1 |= TIM_CR1_UDIS)
#define PHASE_FREE()   (P2M_PHASE_TIM->CR1 &= ~TIM_CR1_UDIS)
#else
#define IS_PHASE(o)    0
#define PHASE_RESET()  ((void)0)
#define PHASE_START()  ((void)0)
#define PHASE_WRITE()  ((void)0)
#define PHASE_HOLD()   ((void)0)
#define PHASE_FREE()   ((void)0)
#endif

#if P2M_NUM_FVAR > 0
static void fvar_hold(void)
{
    for (int k = 0; k < P2M_NUM_FVAR; k++)
        p2m_fvar[k].tim->CR1 |= TIM_CR1_UDIS;
}

static void fvar_free(void)
{
    for (int k = 0; k < P2M_NUM_FVAR; k++)
        p2m_fvar[k].tim->CR1 &= ~TIM_CR1_UDIS;
}

/* frequencia pedida (Hz), limitada a faixa do projeto -> periodo do timer */
static void fvar_write(void)
{
    for (int k = 0; k < P2M_NUM_FVAR; k++) {
        const p2m_fvar_t *v = &p2m_fvar[k];
        float f = p2m_y[v->y_index];
        if (f < v->fmin) f = v->fmin;
        if (f > v->fmax) f = v->fmax;
        v->tim->ARR = (uint32_t)(v->clk / f + 0.5f) - v->sub;
    }
}

/* desarmada ou parada: a proxima partida comeca na frequencia do projeto (freq_pwm) */
static void fvar_off(void)
{
    for (int k = 0; k < P2M_NUM_FVAR; k++)
        p2m_fvar[k].tim->ARR = p2m_fvar[k].arr0;
    fvar_free();
}
#define FVAR_HOLD()    fvar_hold()
#define FVAR_FREE()    fvar_free()
#define FVAR_WRITE()   fvar_write()
#define PWMVAR_OFF()   fvar_off()
#else
#define FVAR_HOLD()    ((void)0)
#define FVAR_FREE()    ((void)0)
#define FVAR_WRITE()   ((void)0)
#define PWMVAR_OFF()   ((void)0)
#endif

#define PWMVAR_BEGIN() do { PHASE_HOLD(); FVAR_HOLD(); FVAR_WRITE(); } while (0)
#define PWMVAR_END()   do { PHASE_WRITE(); FVAR_FREE(); PHASE_FREE(); } while (0)

#endif
