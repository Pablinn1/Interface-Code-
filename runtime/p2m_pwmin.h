/*
 * p2m_pwmin.h - entrada que mede um PWM de fora: duty (0 a 1) e frequencia (Hz).
 *
 * Incluido por p2m_main.c das duas familias (os timers do F1 e do F4 sao iguais nisto). Num
 * projeto sem essa entrada as macros do fim viram nada e o firmware fica igual ao de antes.
 *
 * O timer mede sozinho, sem interrupcao por borda (modo "PWM input"): a subida guarda o tempo
 * desde a subida anterior e zera o contador; a descida guarda o tempo ligado. A tarefa so le os
 * registradores, entao um PWM rapido nao pesa. Cada pino medido ocupa um timer inteiro.
 *
 * duty = tempo ligado do ultimo pulso / periodo. O periodo e uma media, porque com portadora
 * triangular a distancia entre duas subidas muda junto com o duty, embora a frequencia seja fixa
 * (de 0,9 para 0,1 ela vira 1,4 periodo). Essas diferencas se cancelam: somadas, nunca passam de
 * meio periodo. Se a soma passa, foi a frequencia que mudou. Depois de 0 % ou 100 % a captura mede
 * o tempo parado: uma distancia grande demais so vale se repetir varias vezes seguidas.
 * Num PWM de frequencia variavel (vary, ex.: LLC) nao ha media: vale o ultimo periodo.
 *
 * Em 0 % e em 100 % nao ha bordas. Mais de um periodo (+ 1/16) sem nenhuma quer dizer que houve um
 * periodo inteiro sem chavear, com qualquer portadora: o duty passa a ser o nivel do pino.
 */
#ifndef P2M_PWMIN_H
#define P2M_PWMIN_H

#if P2M_NUM_PWMIN > 0

#ifndef P2M_PWMIN_LAG
#define P2M_PWMIN_LAG 0u        /* contagens que faltam nas duas capturas (o contador zera depois da borda) */
#endif
#ifndef PWMIN_CLEAR             /* docs/teste_pwmin.c troca estas duas pelo modelo do timer */
#define PWMIN_CLEAR(t, f) ((t)->SR = ~(f))
#define PWMIN_WAIT()      for (volatile uint32_t i = 0; i < 6u; i++) { }
#endif
#define PWMIN_ALWAYS 0xFFFFFFFFu                 /* tempo ligado: o periodo todo */

typedef struct {
    uint32_t avg16;             /* periodo medio x 16, em contagens (0: ainda nao mediu) */
    int32_t drift;              /* soma das diferencas entre as capturas e a media */
    uint32_t other;             /* captura longe da media, a espera de outras iguais */
    uint32_t high;              /* tempo ligado do ultimo pulso */
    uint32_t raw_per, raw_high; /* ultimas capturas, boas ou nao */
    uint32_t cnt;               /* contador na leitura anterior */
    uint8_t seen;               /* quantas vezes `other` ja se repetiu */
    uint8_t still;              /* 1: parado em 0 % ou 100 %; 2: voltou, mas ainda sem subida */
    uint8_t wrap;               /* o contador deu a volta desde a ultima subida */
    float duty, freq;
} pwmin_state_t;

static pwmin_state_t pwmin_st[P2M_NUM_PWMIN];

static inline uint32_t pwmin_level(const p2m_pwmin_t *p)
{
    return ((p->port->IDR >> p->pin) & 1u) ^ p->invert;
}

static inline uint32_t pwmin_dist(uint32_t a, uint32_t b)
{
    return a > b ? a - b : b - a;
}

/* captura nova da distancia entre subidas (more: houve outras desde a ultima leitura) */
static void pwmin_period(const p2m_pwmin_t *p, pwmin_state_t *s, uint32_t per, int more)
{
    uint32_t avg = s->avg16 >> 4, diff;
    per += P2M_PWMIN_LAG;
    diff = pwmin_dist(per, avg);
    if (avg && !p->vary && diff <= avg >> 7) {                 /* igual a media: so acompanha */
        s->avg16 += (uint32_t)((int32_t)((per << 4) - s->avg16) / 8);
        s->drift -= s->drift / 8;
    } else if (avg && (p->vary || !more) && per <= avg + (avg >> 1) + (avg >> 4)) {
        s->drift += (int32_t)(per - avg);                      /* mudou o duty ou a frequencia? */
        if (p->vary || (s->drift < 0 ? -s->drift : s->drift) > (int32_t)((avg >> 1) + (avg >> 3))) {
            s->avg16 = per << 4;
            s->drift = 0;
        }
    } else {                                                   /* tempo parado, ou frequencia nova */
        if (pwmin_dist(per, s->other) > per >> 5) s->seen = 0u;
        s->other = per;
        s->drift = 0;
        if (++s->seen < (avg ? 4u : 2u)) return;
        s->avg16 = per << 4;
    }
    s->seen = 0u;
    s->freq = p->clk * 16.0f / (float)s->avg16;
}

/* sinal parado: vale o nivel do pino. O filtro do timer ve a borda ~0,15 us depois do pino; se ela
 * chegou bem agora, o sinal nao parou: fica como esta e a proxima leitura resolve. */
static void pwmin_stop(const p2m_pwmin_t *p, pwmin_state_t *s, uint32_t level)
{
    PWMIN_WAIT();
    if ((p->tim->SR & (TIM_SR_CC1IF | TIM_SR_CC2IF)) || pwmin_level(p) != level) return;
    s->still = 1u;
    s->high = level ? PWMIN_ALWAYS : 0u;
    s->duty = (float)level;
    s->freq = 0.0f;
}

static void pwmin_read(void)
{
    for (int k = 0; k < P2M_NUM_PWMIN; k++) {
        const p2m_pwmin_t *p = &p2m_pwmin[k];
        pwmin_state_t *s = &pwmin_st[k];
        TIM_TypeDef *t = p->tim;
        int first = p->ch == 1u;                 /* pino no canal 1: CCR1 = periodo, CCR2 = ligado */
        uint32_t sr = t->SR;
        PWMIN_CLEAR(t, sr & (TIM_SR_UIF | TIM_SR_CC1IF | TIM_SR_CC2IF | TIM_SR_CC1OF | TIM_SR_CC2OF));
        uint32_t per  = first ? t->CCR1 : t->CCR2;
        uint32_t high = first ? t->CCR2 : t->CCR1;
        uint32_t cnt  = t->CNT;                  /* tempo desde a ultima subida */
        /* ler o CCR apaga o aviso de uma captura feita bem nesse instante. Por isso contam tambem o
         * valor novo e, para a subida, o contador ter andado menos que o periodo da tarefa (se o aviso
         * dela ainda esta la, a subida chegou depois da leitura do CCR: fica para a proxima). */
        uint32_t rise_if = first ? TIM_SR_CC1IF : TIM_SR_CC2IF;
        int rise = (sr & rise_if) || per != s->raw_per ||
                   (!(sr & TIM_SR_UIF) && cnt < s->cnt + (p->step >> 1) &&
                    !(t->SR & (rise_if | TIM_SR_UIF)));
        int fall = (sr & (first ? TIM_SR_CC2IF : TIM_SR_CC1IF)) || high != s->raw_high;
        int more = (sr & (first ? TIM_SR_CC1OF : TIM_SR_CC2OF)) != 0u;       /* mais de uma subida */
        s->raw_per = per;
        s->raw_high = high;
        s->cnt = cnt;
        if (sr & TIM_SR_UIF) s->wrap = 1u;

        if (s->still == 1u && !rise && !fall) {
            uint32_t level = pwmin_level(p);
            if ((float)level != s->duty) {       /* o nivel mudou sem aviso: a borda acabou de chegar */
                s->still = 2u;
                if (level) s->wrap = 0u;
            }
        } else {
            /* 100 % por mais tempo que a volta do contador: a descida mede qualquer coisa */
            /* entre duas subidas houve uma descida, com ou sem aviso */
            if (fall || (rise && !s->still)) s->high = (s->wrap && s->high == PWMIN_ALWAYS) ? PWMIN_ALWAYS : high;
            if (rise) {
                if (s->wrap || (s->still && !more)) s->drift = 0;      /* mediu o tempo parado */
                else pwmin_period(p, s, per, more);
                s->wrap = 0u;
            }
            s->still = (!rise && s->still) ? 2u : 0u;
            uint32_t avg = s->avg16 >> 4, late = avg ? avg + (avg >> 4) : p->top;
            if (avg)
                s->duty = (s->high >= avg) ? 1.0f : (float)(s->high + P2M_PWMIN_LAG * (s->high != 0u)) * 16.0f / (float)s->avg16;
            if (s->wrap || cnt > late) {
                uint32_t level = pwmin_level(p);
                uint32_t low = cnt - high + (cnt < high ? p->top + 1u : 0u);         /* desde a descida */
                /* sem descida nesta leitura, ela foi ha pelo menos um periodo da tarefa */
                if (level || low > late || (!fall && p->step > late)) pwmin_stop(p, s, level);
            }
        }
        if (p->u_duty != P2M_PWMIN_NONE) p2m_u[p->u_duty] = s->duty;
        if (p->u_freq != P2M_PWMIN_NONE) p2m_u[p->u_freq] = s->freq;
    }
}

static void pwmin_init(void)
{
    for (int k = 0; k < P2M_NUM_PWMIN; k++) {
        const p2m_pwmin_t *p = &p2m_pwmin[k];
        TIM_TypeDef *t = p->tim;
        int first = p->ch == 1u;
        uint32_t filt = 3u;                      /* ignora pulsos menores que 8 ciclos do timer */
        /* o canal do pino pega a subida (periodo) e o outro canal, no mesmo pino, a descida */
        uint32_t rise_p = p->invert ? 1u : 0u, fall_p = p->invert ? 0u : 1u;
        tim_clock_enable(t);
        pwmin_pin(p);
        t->CR1 = 0;
        t->PSC = p->psc;
        t->ARR = p->top;
        t->CCMR1 = first ? ((1u << 0) | (filt << 4) | (2u << 8) | (filt << 12))
                         : ((2u << 0) | (filt << 4) | (1u << 8) | (filt << 12));
        t->CCER = first ? ((rise_p << 1) | (fall_p << 5)) : ((fall_p << 1) | (rise_p << 5));
        t->CCER |= (1u << 0) | (1u << 4);
        t->SMCR = ((first ? 5u : 6u) << 4) | 4u;    /* a subida filtrada do pino zera o contador */
        t->CR1 = TIM_CR1_URS;                        /* UIF so no estouro da contagem */
        t->EGR = TIM_EGR_UG;
        t->SR = 0;
        t->CR1 |= TIM_CR1_CEN;
    }
}

#define PWMIN_INIT() pwmin_init()
#define PWMIN_READ() pwmin_read()
#else
#define PWMIN_INIT() ((void)0)
#define PWMIN_READ() ((void)0)
#endif

#endif
