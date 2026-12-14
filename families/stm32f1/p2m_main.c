/*
 * p2m_main.c - framework de tempo real para STM32F1 (Cortex-M3, sem FPU),
 * acesso direto a registradores. Mesma cadeia e mesmo protocolo da familia F4:
 *
 *   TIM2 (periodo Ts) --TRGO--> ADC1 grupo injetado (todas as entradas analogicas)
 *   --fim de conversao (JEOC)--> interrupcao: entradas -> blocos -> saidas
 * Sem entradas analogicas, a propria interrupcao do TIM2 dispara a tarefa.
 * Com P2M_SYNC, o TIM2 anda junto com um PWM de portadora triangular: as
 * amostras caem sempre no vale ou no pico da portadora (ADC sincronizado).
 *
 * Diferencas do F1: GPIO configurado por CRL/CRH (sem numero de AF; os pinos de
 * cada timer sao fixos), ADC com calibracao e prescaler no RCC, clock pelo
 * cristal externo (HSE) e JTAG desligado (SWD continua) para liberar PA15/PB3/PB4.
 * Sem FPU: as contas em float sao feitas em software (mais lentas).
 *
 * Telemetria e osciloscopio: USART da placa (na Blue Pill, USART1 em PA9/PA10,
 * ligada a um adaptador USB-serial), 115200 8N1.
 */
#include <stdint.h>
#include <stdlib.h>
#include "stm32f1xx.h"
#include "p2m_config.h"
#include "p2m_hw.h"

extern float p2m_u[];
extern float p2m_y[];
extern float p2m_time;
void p2m_model_start(void);   /* p2m_model.c (gerado): todos os blocos */
void p2m_model_step(void);
extern float * const p2m_param_ptr[];          /* p2m_model.c: parametros ajustaveis */
extern const char * const p2m_param_names[];

#ifndef P2M_TASK_PSC
#define P2M_TASK_PSC 0u
#endif
#ifndef P2M_SYNC
#define P2M_SYNC 0              /* 1 = tarefa e ADC comandados por um PWM */
#endif

/* ---------------------------------------------------------------- estado */
static volatile uint32_t task_count;
static volatile uint32_t calc_cyc_last, calc_cyc_max;     /* so os blocos      */
static volatile uint32_t occ_cnt_max;                     /* desde o disparo    */
static volatile uint32_t overruns;
static volatile int stopped;
static const char * volatile stop_reason;

/* ------------------------------------------------------------ utilidades */
/* configuracao de um pino no F1: 4 bits (CNF[1:0] MODE[1:0]) em CRL/CRH */
#define GPIO_IN_ANALOG   0x0u
#define GPIO_IN_FLOAT    0x4u
#define GPIO_IN_PULL     0x8u      /* pull-up se ODR=1, pull-down se ODR=0 */
#define GPIO_OUT_PP      0x2u      /* saida push-pull, 2 MHz              */
#define GPIO_AF_PP       0xBu      /* funcao alternativa push-pull, 50 MHz */

static void gpio_cfg(GPIO_TypeDef *p, uint32_t pin, uint32_t cfg)
{
    volatile uint32_t *cr = (pin < 8u) ? &p->CRL : &p->CRH;
    uint32_t sh = 4u * (pin & 7u);
    *cr = (*cr & ~(0xFu << sh)) | (cfg << sh);
}

static void gpio_pull(GPIO_TypeDef *p, uint32_t pin, uint32_t pull)
{
    if (pull == 0u) { gpio_cfg(p, pin, GPIO_IN_FLOAT); return; }
    p->BSRR = (pull == 1u) ? (1u << pin) : (1u << (pin + 16u));
    gpio_cfg(p, pin, GPIO_IN_PULL);
}

static void tim_clock_enable(TIM_TypeDef *t)
{
    if (t == TIM1)       RCC->APB2ENR |= RCC_APB2ENR_TIM1EN;
    else if (t == TIM2)  RCC->APB1ENR |= RCC_APB1ENR_TIM2EN;
    else if (t == TIM3)  RCC->APB1ENR |= RCC_APB1ENR_TIM3EN;
    else if (t == TIM4)  RCC->APB1ENR |= RCC_APB1ENR_TIM4EN;
    (void)RCC->APB1ENR;
}

static volatile uint32_t *tim_ccr(TIM_TypeDef *t, uint32_t ch)
{
    return &t->CCR1 + (ch - 1u);
}

/* ------------------------------------------------------------------ clock */
static void clock_fail(void)
{
    /* o cristal (HSE) nao partiu: sem ele os tempos e a serial ficam errados */
    RCC->APB2ENR |= RCC_APB2ENR_IOPCEN;
#if P2M_HAS_LED
    gpio_cfg(P2M_LED_PORT, P2M_LED_PIN, GPIO_OUT_PP);
    for (;;) {                                   /* pisca muito rapido = falha */
        P2M_LED_PORT->ODR ^= 1u << P2M_LED_PIN;
        for (volatile uint32_t i = 0; i < 60000u; i++) { }
    }
#else
    for (;;) { }
#endif
}

static void clock_init(void)
{
    RCC->CR |= RCC_CR_HSEON;
    uint32_t n = 0;
    while (!(RCC->CR & RCC_CR_HSERDY))
        if (++n > 2000000u) clock_fail();

    FLASH->ACR = FLASH_ACR_PRFTBE | P2M_FLASH_WS;

    RCC->CR &= ~RCC_CR_PLLON;
    while (RCC->CR & RCC_CR_PLLRDY) { }
    RCC->CFGR = P2M_CFGR_CLOCK;                  /* PLL do HSE + prescalers */
    RCC->CR |= RCC_CR_PLLON;
    while (!(RCC->CR & RCC_CR_PLLRDY)) { }

    RCC->CFGR |= RCC_CFGR_SW_PLL;
    while ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_PLL) { }
    SystemCoreClock = P2M_SYSCLK_HZ;

    RCC->APB2ENR |= RCC_APB2ENR_IOPAEN | RCC_APB2ENR_IOPBEN |
                    RCC_APB2ENR_IOPCEN | RCC_APB2ENR_AFIOEN;
    (void)RCC->APB2ENR;
    /* JTAG desligado, SWD ligado: libera PA15, PB3 e PB4 */
    AFIO->MAPR = (AFIO->MAPR & ~AFIO_MAPR_SWJ_CFG) | AFIO_MAPR_SWJ_CFG_JTAGDISABLE;

    /* contador de ciclos para medir o tempo dos blocos */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

/* ------------------------------------------------------------------- UART */
static void uart_init(void)
{
    P2M_UART_RCC_ENABLE();
    gpio_cfg(P2M_UART_TX_PORT, P2M_UART_TX_PIN, GPIO_AF_PP);
    gpio_pull(P2M_UART_RX_PORT, P2M_UART_RX_PIN, 1u);   /* pull-up: sem adaptador, fica quieto */
    P2M_UART->BRR = P2M_UART_BRR;
    P2M_UART->CR1 = USART_CR1_TE | USART_CR1_RE | USART_CR1_RXNEIE | USART_CR1_UE;
    NVIC_SetPriority(P2M_UART_IRQn, 3);          /* abaixo da tarefa de tempo real */
    NVIC_EnableIRQ(P2M_UART_IRQn);
}

/* bytes recebidos ficam aqui ate o laco principal ler (nada se perde enquanto
 * a placa envia telemetria ou uma captura do osciloscopio) */
#define RX_SIZE 128u
static volatile uint8_t rx_buf[RX_SIZE];
static volatile uint32_t rx_head, rx_tail;

void P2M_UART_IRQHandler(void)
{
    uint32_t sr = P2M_UART->SR;
    if (sr & (USART_SR_RXNE | USART_SR_ORE)) {
        uint8_t c = (uint8_t)P2M_UART->DR;      /* ler DR tambem limpa o ORE */
        if (sr & USART_SR_RXNE) {
            uint32_t h = rx_head, n = (h + 1u) % RX_SIZE;
            if (n != rx_tail) { rx_buf[h] = c; rx_head = n; }
        }
    }
}

static void uart_putc(char c)
{
    while (!(P2M_UART->SR & USART_SR_TXE)) { }
    P2M_UART->DR = (uint8_t)c;
}

static void uart_puts(const char *s)
{
    while (*s) uart_putc(*s++);
}

static void uart_putu(uint32_t v)
{
    char b[11]; int i = 0;
    do { b[i++] = (char)('0' + v % 10u); v /= 10u; } while (v);
    while (i) uart_putc(b[--i]);
}

static void uart_putg(float v)       /* notacao cientifica, 6 digitos; sem printf */
{
    if (v != v) { uart_puts("nan"); return; }
    if (v < 0) { uart_putc('-'); v = -v; }
    if (v > 3.0e38f) { uart_puts("inf"); return; }
    if (v < 1.0e-30f) { uart_putc('0'); return; }
    int e = 0;
    while (v >= 10.0f) { v *= 0.1f; e++; }
    while (v < 1.0f)   { v *= 10.0f; e--; }
    uint32_t m = (uint32_t)(v * 100000.0f + 0.5f);
    if (m >= 1000000u) { m /= 10u; e++; }
    uart_putc((char)('0' + m / 100000u));
    uart_putc('.');
    for (uint32_t d = 10000u; d; d /= 10u) uart_putc((char)('0' + (m / d) % 10u));
    uart_putc('e');
    if (e < 0) { uart_putc('-'); e = -e; }
    uart_putu((uint32_t)e);
}

static void uart_putbytes(const void *p, uint32_t n)
{
    const uint8_t *b = (const uint8_t *)p;
    while (n--) uart_putc((char)*b++);
}

/* ------------------------------------------------------------- saidas */
static void outputs_write(void)
{
    for (int k = 0; k < P2M_NUM_PWM; k++) {
        const p2m_pwm_t *o = &p2m_pwm[k];
        float d = (p2m_y[o->y_index] - o->vmin) / (o->vmax - o->vmin);
        if (d < 0.0f) d = 0.0f;
        if (d > 1.0f) d = 1.0f;
        uint32_t arr = o->tim->ARR;
        uint32_t top = (o->tim->CR1 & TIM_CR1_CMS) ? arr : arr + 1u;
        *tim_ccr(o->tim, o->ch) = (uint32_t)(d * (float)top + 0.5f);
    }
    for (int k = 0; k < P2M_NUM_DOUT; k++) {
        const p2m_dout_t *o = &p2m_dout[k];
        o->port->BSRR = (p2m_y[o->y_index] > o->threshold) ? (1u << o->pin)
                                                           : (1u << (o->pin + 16u));
    }
}

static void safe_stop(const char *why)
{
    __disable_irq();
    stopped = 1;
    stop_reason = why;
    TIM2->CR1 &= ~TIM_CR1_CEN;
    for (int k = 0; k < P2M_NUM_PWMTIM; k++) {
        TIM_TypeDef *t = p2m_pwmtim[k].tim;
        t->CCR1 = t->CCR2 = t->CCR3 = t->CCR4 = 0;
        t->EGR = TIM_EGR_UG;
        if (t == TIM1) t->BDTR &= ~TIM_BDTR_MOE;   /* pinos em alta impedancia */
        t->CCER = 0;
    }
    for (int k = 0; k < P2M_NUM_DOUT; k++)
        p2m_dout[k].port->BSRR = 1u << (p2m_dout[k].pin + 16u);
    __enable_irq();
}

void p2m_fault(const char *msg)        /* SetErrorMessage() / erro do Coder */
{
    safe_stop(msg);
}

/* -------------------------------------------------------- osciloscopio
 * Grava os sinais dos blocos (u... depois y...) num buffer circular a cada
 * `decim` periodos. Com gatilho, guarda `pre` amostras antes do disparo.
 * Quando termina, o laco principal envia tudo pela serial (binario float32).
 */
enum { SC_IDLE, SC_ARMED, SC_POST, SC_DONE };
static float scope_buf[P2M_SCOPE_N * P2M_SCOPE_CH];
static volatile uint32_t scope_state, scope_force;
static uint32_t scope_decim = 1u, scope_div, scope_w, scope_count, scope_pre, scope_left;
static int32_t scope_trig = -1;
static uint32_t scope_rising = 1u;
static float scope_level, scope_prev;

static inline float sig_value(uint32_t k)
{
    return (k < P2M_NUM_U) ? p2m_u[k] : p2m_y[k - P2M_NUM_U];
}

static inline void scope_sample(void)
{
    uint32_t st = scope_state;
    if (st != SC_ARMED && st != SC_POST) return;
    if (++scope_div < scope_decim) return;
    scope_div = 0;
    float *row = &scope_buf[scope_w * P2M_SCOPE_CH];
    for (uint32_t k = 0; k < P2M_SCOPE_CH; k++) row[k] = sig_value(k);
    scope_w = (scope_w + 1u == P2M_SCOPE_N) ? 0u : scope_w + 1u;

    if (st == SC_ARMED) {
        if (scope_count < 0xFFFFFFF0u) scope_count++;
        float v = (scope_trig >= 0) ? row[scope_trig] : 0.0f;
        int hit = 0;
        if (scope_count > scope_pre) {               /* ja tem as amostras de antes */
            if (scope_trig < 0 || scope_force) hit = 1;
            else if (scope_count > 1u)
                hit = scope_rising ? (scope_prev < scope_level && v >= scope_level)
                                   : (scope_prev > scope_level && v <= scope_level);
        }
        scope_prev = v;
        if (hit) {
            scope_left = P2M_SCOPE_N - scope_pre - 1u;
            scope_state = scope_left ? SC_POST : SC_DONE;
        }
    } else if (--scope_left == 0u) {
        scope_state = SC_DONE;
    }
}

/* ------------------------------------------------------------- tarefa */
static inline void task_step(void)
{
    TIM2->SR = ~TIM_SR_UIF;   /* se voltar a 1 ate o fim: estourou o periodo */

    for (int k = 0; k < P2M_NUM_AIN; k++) {
        const p2m_ain_t *a = &p2m_ain[k];
        uint32_t raw = (&ADC1->JDR1)[k] & 0xFFFu;
        p2m_u[a->u_index] = (float)raw * (P2M_ADC_VREF / P2M_ADC_FULL) * a->scale + a->offset;
    }
    for (int k = 0; k < P2M_NUM_DIN; k++) {
        const p2m_din_t *d = &p2m_din[k];
        uint32_t v = (d->port->IDR >> d->pin) & 1u;
        p2m_u[d->u_index] = (float)(v ^ d->invert);
    }

    uint32_t c0 = DWT->CYCCNT;
    p2m_model_step();
    uint32_t cyc = DWT->CYCCNT - c0;
    static uint64_t steps;
    p2m_time = (float)(++steps) * P2M_TS;

    if (!stopped) outputs_write();

    calc_cyc_last = cyc;
    if (cyc > calc_cyc_max) calc_cyc_max = cyc;
    uint32_t occ = TIM2->CNT;
    if (occ > occ_cnt_max) occ_cnt_max = occ;
    task_count++;
    scope_sample();

    if (TIM2->SR & TIM_SR_UIF) {
        overruns++;
        occ_cnt_max = P2M_TASK_ARR + 1u;
        if (P2M_ON_OVERRUN_STOP)
            safe_stop("estouro de tempo: o calculo dos blocos nao coube no periodo");
    }
}

void ADC1_2_IRQHandler(void)
{
    if (ADC1->SR & ADC_SR_JEOC) {
        ADC1->SR = ~(ADC_SR_JEOC | ADC_SR_JSTRT);
        task_step();
    }
}

void TIM2_IRQHandler(void)
{
    if (P2M_NUM_AIN == 0 && (TIM2->SR & TIM_SR_UIF))
        task_step();
}

/* --------------------------------------------------------- perifericos */
static void delay_cycles(uint32_t n)
{
    uint32_t t0 = DWT->CYCCNT;
    while (DWT->CYCCNT - t0 < n) { }
}

static void inputs_init(void)
{
    for (int k = 0; k < P2M_NUM_DIN; k++)
        gpio_pull(p2m_din[k].port, p2m_din[k].pin, p2m_din[k].pull);
    if (P2M_NUM_AIN == 0) return;

    RCC->APB2ENR |= RCC_APB2ENR_ADC1EN;          /* clock do ADC: prescaler no RCC */
    (void)RCC->APB2ENR;

    uint32_t jsqr = (uint32_t)(P2M_NUM_AIN - 1) << ADC_JSQR_JL_Pos;
    for (int k = 0; k < P2M_NUM_AIN; k++) {
        const p2m_ain_t *a = &p2m_ain[k];
        gpio_cfg(a->port, a->pin, GPIO_IN_ANALOG);
        uint32_t ch = a->channel;
        jsqr |= ch << (5u * (uint32_t)((k + 1) + 3 - P2M_NUM_AIN));  /* rank k+1 */
        if (ch < 10u) ADC1->SMPR2 |= (uint32_t)P2M_ADC_SMP << (3u * ch);
        else          ADC1->SMPR1 |= (uint32_t)P2M_ADC_SMP << (3u * (ch - 10u));
    }

    ADC1->CR2 = ADC_CR2_ADON;                    /* liga o ADC */
    delay_cycles(P2M_SYSCLK_HZ / 100000u);       /* ~10 us para estabilizar */
    ADC1->CR2 |= ADC_CR2_RSTCAL;                 /* calibracao (obrigatoria no F1) */
    while (ADC1->CR2 & ADC_CR2_RSTCAL) { }
    ADC1->CR2 |= ADC_CR2_CAL;
    while (ADC1->CR2 & ADC_CR2_CAL) { }

    ADC1->JSQR = jsqr;
    ADC1->CR1 = ADC_CR1_SCAN | ADC_CR1_JEOCIE;
    ADC1->CR2 |= (2u << ADC_CR2_JEXTSEL_Pos) |   /* disparo: TIM2 TRGO */
                 ADC_CR2_JEXTTRIG;
    NVIC_SetPriority(ADC1_2_IRQn, 0);
    NVIC_EnableIRQ(ADC1_2_IRQn);
}

static void outputs_init(void)
{
    for (int k = 0; k < P2M_NUM_PWMTIM; k++) {
        TIM_TypeDef *t = p2m_pwmtim[k].tim;
        tim_clock_enable(t);
        t->CR1 = 0;
        t->PSC = 0;
        t->ARR = p2m_pwmtim[k].arr;
        t->CR1 = TIM_CR1_ARPE | (p2m_pwmtim[k].center ? TIM_CR1_CMS_0 : 0u);
    }
    for (int k = 0; k < P2M_NUM_PWM; k++) {
        const p2m_pwm_t *o = &p2m_pwm[k];
        TIM_TypeDef *t = o->tim;
        uint32_t oc = (6u << 4) | (1u << 3);            /* PWM modo 1 + preload */
        if (o->ch == 1u) t->CCMR1 = (t->CCMR1 & ~0x00FFu) | oc;
        if (o->ch == 2u) t->CCMR1 = (t->CCMR1 & ~0xFF00u) | (oc << 8);
        if (o->ch == 3u) t->CCMR2 = (t->CCMR2 & ~0x00FFu) | oc;
        if (o->ch == 4u) t->CCMR2 = (t->CCMR2 & ~0xFF00u) | (oc << 8);
        *tim_ccr(t, o->ch) = 0;
        t->CCER |= 1u << (4u * (o->ch - 1u));
        gpio_cfg(o->port, o->pin, GPIO_AF_PP);
    }
    for (int k = 0; k < P2M_NUM_PWMTIM; k++) {
        TIM_TypeDef *t = p2m_pwmtim[k].tim;
        if (t == TIM1) t->BDTR |= TIM_BDTR_MOE;
        t->EGR = TIM_EGR_UG;
    }
    for (int k = 0; k < P2M_NUM_DOUT; k++) {
        p2m_dout[k].port->BSRR = 1u << (p2m_dout[k].pin + 16u);
        gpio_cfg(p2m_dout[k].port, p2m_dout[k].pin, GPIO_OUT_PP);
    }
}

static void task_timer_init(void)
{
    tim_clock_enable(TIM2);
    TIM2->CR1 = 0;
    TIM2->PSC = P2M_TASK_PSC;
    TIM2->ARR = P2M_TASK_ARR;
    TIM2->CR2 = (2u << TIM_CR2_MMS_Pos);              /* TRGO = update */
    TIM2->EGR = TIM_EGR_UG;
    TIM2->SR = 0;
#if P2M_SYNC
    /* ADC sincronizado com o PWM: o TIM2 vira escravo do timer do PWM e so parte
     * quando ele liga, no mesmo ciclo de clock (modo gatilho). Como o periodo da
     * tarefa e um numero inteiro de periodos do PWM, toda amostra cai no mesmo ponto
     * da portadora triangular (vale ou pico), longe das bordas de chaveamento. */
    P2M_SYNC_TIM->CR2 = (P2M_SYNC_TIM->CR2 & ~TIM_CR2_MMS) | (1u << TIM_CR2_MMS_Pos);  /* TRGO = enable */
    TIM2->SMCR = (P2M_SYNC_ITR << TIM_SMCR_TS_Pos) | (6u << TIM_SMCR_SMS_Pos);         /* gatilho     */
    TIM2->CNT = P2M_SYNC_CNT0;                    /* fase: 0 = vale; senao, o pico */
#endif
    if (P2M_NUM_AIN == 0) {
        TIM2->DIER = TIM_DIER_UIE;
        NVIC_SetPriority(TIM2_IRQn, 0);
        NVIC_EnableIRQ(TIM2_IRQn);
    }
}

static void start_all(void)
{
    for (int k = 0; k < P2M_NUM_PWMTIM; k++) {
#if P2M_SYNC
        if (p2m_pwmtim[k].tim == P2M_SYNC_TIM) continue;    /* este liga por ultimo */
#endif
        p2m_pwmtim[k].tim->CR1 |= TIM_CR1_CEN;
    }
#if P2M_SYNC
    P2M_SYNC_TIM->CR1 |= TIM_CR1_CEN;             /* liga o PWM e, junto, o TIM2 */
#else
    TIM2->CR1 |= TIM_CR1_CEN;
#endif
}

/* ------------------------------------------------- protocolo serial
 * Placa -> PC (linhas de texto, campos separados por '|'):
 *   #INFO|modelo|placa|Ts|N|CH|NU|u0,u1,..,y0,..   identificacao
 *   #T|tarefas|calc_us|calc_max_us|ocup_max_%|estouros|parado|v0,v1,...
 *   #STOP|motivo
 *   #SCOPE|N|CH|dt|pre  + N*CH float32 (little endian) + "\n#END\n"
 *   #PARAM|N|nome0,nome1,...|v0,v1,...             parametros ajustaveis
 * PC -> placa (uma letra + numeros, fim de linha '\n'):
 *   I  identificacao (+ #PARAM)     R  zera os maximos
 *   S decim canal nivel borda pre   arma uma captura (canal -1 = sem gatilho)
 *   F  forca o disparo      X  cancela a captura
 *   P indice valor          muda um parametro ao vivo (responde #PARAM)
 */
#define P2M_NUM_SIG (P2M_NUM_U + P2M_NUM_Y)
#define P2M_TELE_SIG (P2M_NUM_SIG < 16 ? P2M_NUM_SIG : 16)

static void send_info(void)
{
    uart_puts("#INFO|" P2M_MODEL_NAME "|" P2M_BOARD_NAME "|");
    uart_putg(P2M_TS);
    uart_putc('|'); uart_putu(P2M_SCOPE_N);
    uart_putc('|'); uart_putu(P2M_SCOPE_CH);
    uart_putc('|'); uart_putu(P2M_NUM_U);
    uart_putc('|');
    for (int i = 0; i < P2M_NUM_U; i++) { if (i) uart_putc(','); uart_puts(p2m_u_names[i]); }
    for (int i = 0; i < P2M_NUM_Y; i++) {
        if (i || P2M_NUM_U) uart_putc(',');
        uart_puts(p2m_y_names[i]);
    }
    uart_putc('\n');
}

static void send_params(void)        /* #PARAM|N|nome0,nome1,...|v0,v1,... */
{
#if P2M_NUM_PARAM > 0
    uart_puts("#PARAM|"); uart_putu(P2M_NUM_PARAM); uart_putc('|');
    for (int i = 0; i < P2M_NUM_PARAM; i++) { if (i) uart_putc(','); uart_puts(p2m_param_names[i]); }
    uart_putc('|');
    for (int i = 0; i < P2M_NUM_PARAM; i++) { if (i) uart_putc(','); uart_putg(*p2m_param_ptr[i]); }
    uart_putc('\n');
#endif
}

static void telemetry(void)
{
    const float us_per_cyc = 1e6f / (float)P2M_SYSCLK_HZ;
    uart_puts("#T|"); uart_putu(task_count);
    uart_putc('|'); uart_putg((float)calc_cyc_last * us_per_cyc);
    uart_putc('|'); uart_putg((float)calc_cyc_max * us_per_cyc);
    uart_putc('|'); uart_putg((float)occ_cnt_max * 100.0f / (float)(P2M_TASK_ARR + 1u));
    uart_putc('|'); uart_putu(overruns);
    uart_putc('|'); uart_putc(stopped ? '1' : '0');
    uart_putc('|');
    for (uint32_t k = 0; k < P2M_TELE_SIG; k++) {
        if (k) uart_putc(',');
        uart_putg(sig_value(k));
    }
    uart_putc('\n');
    if (stopped) {
        uart_puts("#STOP|");
        uart_puts(stop_reason ? stop_reason : "?");
        uart_putc('\n');
    }
}

static void scope_send(void)
{
    uart_puts("#SCOPE|"); uart_putu(P2M_SCOPE_N);
    uart_putc('|'); uart_putu(P2M_SCOPE_CH);
    uart_putc('|'); uart_putg(P2M_TS * (float)scope_decim);
    uart_putc('|'); uart_putu(scope_pre);
    uart_putc('\n');
    uint32_t r = scope_w;                       /* amostra mais antiga */
    for (uint32_t i = 0; i < P2M_SCOPE_N; i++) {
        uart_putbytes(&scope_buf[r * P2M_SCOPE_CH], 4u * P2M_SCOPE_CH);
        r = (r + 1u == P2M_SCOPE_N) ? 0u : r + 1u;
    }
    uart_puts("\n#END\n");
    scope_state = SC_IDLE;
}

static void command(char *s)
{
    char *p = s + 1;
    switch (s[0]) {
    case 'I': send_info(); send_params(); break;
    case 'P': {                                 /* P indice valor: muda um parametro */
        char *e;
        long i = strtol(p, &e, 10);
        if (e == p) break;
        p = e;
        float v = strtof(p, &e);
        if (e == p || v != v || v - v != 0.0f) break;          /* sem numero, nan ou inf */
        if (i >= 0 && i < (long)P2M_NUM_PARAM) *p2m_param_ptr[i] = v;
        send_params();
        break;
    }
    case 'R': calc_cyc_max = 0; occ_cnt_max = 0; break;
    case 'F': scope_force = 1; break;
    case 'X': scope_state = SC_IDLE; break;
    case 'S': {
        long decim = strtol(p, &p, 10);
        long ch    = strtol(p, &p, 10);
        float lvl  = strtof(p, &p);
        long edge  = strtol(p, &p, 10);
        long pre   = strtol(p, &p, 10);
        scope_state = SC_IDLE;
        __DMB();
        scope_decim = (decim < 1) ? 1u : (uint32_t)decim;
        scope_trig = (ch >= 0 && ch < (long)P2M_SCOPE_CH) ? (int32_t)ch : -1;
        scope_level = lvl;
        scope_rising = edge ? 1u : 0u;
        scope_pre = (scope_trig < 0 || pre < 0) ? 0u :
                    (pre >= (long)P2M_SCOPE_N) ? P2M_SCOPE_N - 1u : (uint32_t)pre;
        scope_div = scope_decim - 1u;           /* primeira amostra ja no proximo periodo */
        scope_w = 0; scope_count = 0; scope_force = 0;
        __DMB();
        scope_state = SC_ARMED;
        break;
    }
    default: break;
    }
}

static void uart_poll_rx(void)
{
    static char line[64];
    static uint32_t len;
    while (rx_tail != rx_head) {
        char c = (char)rx_buf[rx_tail];
        rx_tail = (rx_tail + 1u) % RX_SIZE;
        if (c == '\n' || c == '\r') {
            if (len) { line[len] = 0; command(line); }
            len = 0;
        } else if (len < sizeof(line) - 1u) {
            line[len++] = c;
        }
    }
}

/* --------------------------------------------------------------- main */
int main(void)
{
    clock_init();
    uart_init();
#if P2M_HAS_LED
    gpio_cfg(P2M_LED_PORT, P2M_LED_PIN, GPIO_OUT_PP);
#endif
    uart_puts("\n[p2m] " P2M_MODEL_NAME " em " P2M_BOARD_NAME "\n");
    send_info();
    send_params();

    inputs_init();
    outputs_init();
    task_timer_init();
    p2m_model_start();
    if (!stopped) start_all();

    uint32_t t_last = DWT->CYCCNT, t_led = t_last;
    for (;;) {
        uart_poll_rx();
        if (scope_state == SC_DONE) scope_send();
        if (DWT->CYCCNT - t_last >= P2M_SYSCLK_HZ / 4u) {   /* 4 vezes por segundo */
            t_last = DWT->CYCCNT;
            telemetry();
        }
#if P2M_HAS_LED
        /* LED: pisca devagar (1 Hz) = rodando; pisca rapido (4 Hz) = parado por falha */
        if (DWT->CYCCNT - t_led >= (stopped ? P2M_SYSCLK_HZ / 8u : P2M_SYSCLK_HZ / 2u)) {
            t_led = DWT->CYCCNT;
            P2M_LED_PORT->ODR ^= 1u << P2M_LED_PIN;
        }
#else
        (void)t_led;
#endif
    }
}
