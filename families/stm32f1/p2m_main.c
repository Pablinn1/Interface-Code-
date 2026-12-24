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
 * Seguranca: a placa parte DESARMADA (saidas em 0, blocos parados) e so liga as
 * saidas com o comando A do painel (ou sozinha, com P2M_AUTO_ARM). Desarma se o
 * painel parar de mandar sinal de vida, se o botao da placa for apertado ou com o
 * comando D. Para de vez (ate reiniciar) em estouro de tempo, erro dos blocos,
 * entrada fora do limite de protecao, falha grave do processador (HardFault) ou
 * reinicio pelo watchdog (IWDG, que reinicia a placa se a tarefa travar).
 *
 * Diferencas do F1: GPIO configurado por CRL/CRH (sem numero de AF; os pinos de
 * cada timer sao fixos), ADC com calibracao e prescaler no RCC, clock pelo
 * cristal externo (HSE) e JTAG desligado (SWD continua) para liberar PA15/PB3/PB4.
 * Sem FPU: as contas em float sao feitas em software (mais lentas).
 *
 * PWM complementar e break: iguais ao F4 (veja families/stm32f4/p2m_main.c). Pinos
 * do TIM1 sem remapeamento: CH1..3 em PA8..PA10, CH1N..3N em PB13..PB15, BKIN em PB12.
 *
 * Frequencia e fase do PWM vindas do codigo: iguais ao F4.
 *
 * Telemetria e osciloscopio: USART da placa (na Blue Pill, USART1 em PA9/PA10,
 * ligada a um adaptador USB-serial), 115200 8N1. Se o projeto usar PA9/PA10
 * (P2M_UART_ENABLED = 0), a USART fica desligada e o painel vai so pelo ST-LINK.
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
#ifndef P2M_AUTO_ARM
#define P2M_AUTO_ARM 0          /* 1 = arma sozinha ao ligar (sem painel) */
#endif
#ifndef P2M_HAS_BUTTON
#define P2M_HAS_BUTTON 0        /* 1 = botao da placa desarma */
#endif
#ifndef P2M_LED_ACTIVE_LOW
#define P2M_LED_ACTIVE_LOW 0
#endif
#ifndef P2M_WDG_PR
#define P2M_WDG_PR 2u           /* LSI / 16 */
#define P2M_WDG_RLR 500u
#endif
#ifndef P2M_NUM_PWMN
#define P2M_NUM_PWMN 0          /* saidas complementares (CHxN) do TIM1 */
#endif
#ifndef P2M_BRK
#define P2M_BRK 0               /* 1 = entrada de break do TIM1 (desliga por hardware) */
#endif
#ifndef P2M_NUM_FVAR
#define P2M_NUM_FVAR 0          /* timers com a frequencia vinda do codigo */
#endif
#ifndef P2M_NUM_PWMIN
#define P2M_NUM_PWMIN 0         /* entradas que medem um PWM de fora */
#endif
#ifndef P2M_UART_ENABLED
#define P2M_UART_ENABLED 1      /* 0 = pinos da serial usados no projeto: painel so pelo ST-LINK */
#endif
#define WDG_KICK() (IWDG->KR = 0xAAAAu)          /* alimenta o watchdog */

/* ---------------------------------------------------------------- estado */
static volatile uint32_t task_count;
static volatile uint32_t calc_cyc_last, calc_cyc_max;     /* so os blocos      */
static volatile uint32_t occ_cnt_max;                     /* desde o disparo    */
static volatile uint32_t overruns;
static volatile int stopped;                              /* falha: ate reiniciar */
static const char * volatile stop_reason;
static volatile int stop_sig = -1;                        /* entrada fora do limite */
static volatile int stop_ysig = -1;                       /* saida NaN ou infinito  */
static volatile float stop_val;
static volatile int armed;                                /* saidas ligadas       */
static volatile int armed_by_host;                        /* exige sinal de vida  */
static const char * volatile disarm_reason;
static uint64_t steps;                                    /* passos desde que armou */
static uint32_t t_rx;                                     /* ultimo byte do PC (DWT) */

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

/* pino de PWM fora do timer: saida comum em 0 (desarmada/falha) ou de volta ao timer */
static void pin_low(GPIO_TypeDef *p, uint32_t pin)
{
    p->BSRR = 1u << (pin + 16u);                 /* primeiro o nivel 0, depois o modo */
    gpio_cfg(p, pin, GPIO_OUT_PP);
}

static void pin_pwm(const p2m_pwm_t *o)
{
    gpio_cfg(o->port, o->pin, GPIO_AF_PP);
}

#if P2M_NUM_PWMN > 0
static void pin_pwmn(const p2m_pwmn_t *n)
{
    gpio_cfg(n->port, n->pin, GPIO_AF_PP);
}
#endif

#if P2M_HAS_BUTTON
static void pin_in_pullup(GPIO_TypeDef *p, uint32_t pin)
{
    gpio_pull(p, pin, 1u);
}
#endif

static void led_set(int on)
{
#if P2M_HAS_LED
    P2M_LED_PORT->BSRR = ((on != 0) ^ P2M_LED_ACTIVE_LOW) ? (1u << P2M_LED_PIN)
                                                          : (1u << (P2M_LED_PIN + 16u));
#else
    (void)on;
#endif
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
/* Com P2M_UART_ENABLED = 0 os pinos da serial sao usados pelo projeto (ex.: PWM do TIM1
 * em PA9/PA10): a USART nao e ligada (nem disputa o pino, nem le o PWM como comando) e
 * o painel vai so pelo RTT. */
static void uart_init(void)
{
#if P2M_UART_ENABLED
    P2M_UART_RCC_ENABLE();
    gpio_cfg(P2M_UART_TX_PORT, P2M_UART_TX_PIN, GPIO_AF_PP);
    gpio_pull(P2M_UART_RX_PORT, P2M_UART_RX_PIN, 1u);   /* pull-up: sem adaptador, fica quieto */
    P2M_UART->BRR = P2M_UART_BRR;
    P2M_UART->CR1 = USART_CR1_TE | USART_CR1_RE | USART_CR1_RXNEIE | USART_CR1_UE;
    NVIC_SetPriority(P2M_UART_IRQn, 3);          /* abaixo da tarefa de tempo real */
    NVIC_EnableIRQ(P2M_UART_IRQn);
#endif
}

/* bytes recebidos ficam aqui ate o laco principal ler (nada se perde enquanto
 * a placa envia telemetria ou uma captura do osciloscopio) */
#define RX_SIZE 128u
static volatile uint8_t rx_buf[RX_SIZE];
static volatile uint32_t rx_head, rx_tail;

#if P2M_UART_ENABLED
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
#endif

/* ------------------------------------------- canal pelo ST-LINK (RTT)
 * O mesmo protocolo da serial, mas por memoria: o PC le e escreve estes buffers
 * pelo cabo de gravacao (SWD) com a placa rodando (OpenOCD, comando "rtt").
 * Serve para placas sem porta COM, como a Blue Pill com ST-LINK V2 avulso.
 * Formato do SEGGER RTT, no inicio da RAM (secao .p2m_rtt do linker). */
typedef struct {
    const char *name;
    char *buf;
    uint32_t size;
    volatile uint32_t wr;           /* quem escreve avanca wr */
    volatile uint32_t rd;           /* quem le avanca rd      */
    uint32_t flags;
} rtt_chan_t;

typedef struct {
    char id[16];                    /* "SEGGER RTT": o OpenOCD procura isto */
    int32_t n_up, n_down;
    rtt_chan_t up, down;            /* placa -> PC, PC -> placa */
} rtt_cb_t;

#define RTT_UP_SIZE   1024u
#define RTT_DOWN_SIZE 128u
static char rtt_up_buf[RTT_UP_SIZE];
static char rtt_down_buf[RTT_DOWN_SIZE];
static rtt_cb_t rtt_cb __attribute__((section(".p2m_rtt"), used));
static volatile int rtt_host;       /* o PC mandou algo ha menos de 2 s: esta ouvindo */
static uint32_t t_rtt;

static void rtt_init(void)
{
    volatile char *p = (volatile char *)&rtt_cb;
    for (uint32_t i = 0; i < sizeof rtt_cb; i++) p[i] = 0;
    rtt_cb.n_up = 1;
    rtt_cb.n_down = 1;
    rtt_cb.up.name = "p2m";
    rtt_cb.up.buf = rtt_up_buf;
    rtt_cb.up.size = RTT_UP_SIZE;
    rtt_cb.down.name = "p2m";
    rtt_cb.down.buf = rtt_down_buf;
    rtt_cb.down.size = RTT_DOWN_SIZE;
    __DMB();
    const char *id = "SEGGER RTT";              /* por ultimo: so acha depois de pronto */
    for (int i = 0; id[i]; i++) rtt_cb.id[i] = id[i];
    __DMB();
}

static void rtt_putc(char c)
{
    /* so escreve com o painel presente; ele comeca a ouvir entre duas linhas
     * (o laco principal le os comandos entre uma mensagem e outra) */
    if (!rtt_host) return;
    uint32_t w = rtt_cb.up.wr, n = (w + 1u == RTT_UP_SIZE) ? 0u : w + 1u;
    if (n == rtt_cb.up.rd) {                    /* cheio: o PC le a cada poucos ms */
        uint32_t t0 = DWT->CYCCNT;
        while (n == rtt_cb.up.rd) {
            if (stopped) WDG_KICK();
            if (DWT->CYCCNT - t0 > P2M_SYSCLK_HZ / 4u) { rtt_host = 0; return; }
        }
    }
    rtt_up_buf[w] = c;
    __DMB();
    rtt_cb.up.wr = n;
}

static int rtt_getc(void)
{
    uint32_t r = rtt_cb.down.rd;
    if (r == rtt_cb.down.wr || r >= RTT_DOWN_SIZE) return -1;
    char c = rtt_down_buf[r];
    __DMB();
    rtt_cb.down.rd = (r + 1u == RTT_DOWN_SIZE) ? 0u : r + 1u;
    return (unsigned char)c;
}

static void uart_putc(char c)
{
    rtt_putc(c);                         /* painel pelo ST-LINK */
#if P2M_UART_ENABLED
    while (!(P2M_UART->SR & USART_SR_TXE))
        if (stopped) WDG_KICK();         /* parada, a tarefa nao alimenta mais o watchdog */
    P2M_UART->DR = (uint8_t)c;
#endif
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
/* saida de bloco NaN ou infinito (erro numerico, ex.: divisao por zero): indice ou -1.
 * Sem a checagem, +infinito vira duty 100 % e NaN vira duty 0 por acaso (conversao
 * indefinida em C). Olha so os bits (expoente todo em 1): barato tambem sem FPU. */
static int bad_output(void)
{
    for (int i = 0; i < P2M_NUM_Y; i++) {
        union { float f; uint32_t u; } c = { .f = p2m_y[i] };
        if ((c.u & 0x7F800000u) == 0x7F800000u) return i;
    }
    return -1;
}

#include "p2m_pwmvar.h"

#if P2M_NUM_PWMIN > 0
static void pwmin_pin(const p2m_pwmin_t *p)
{
    gpio_pull(p->port, p->pin, p->pull);     /* no F1 a entrada do timer e o pino como entrada */
}
#endif
#include "p2m_pwmin.h"

static void outputs_write(void)
{
    PWMVAR_BEGIN();              /* frequencia nova; segura a troca dos registradores */
    for (int k = 0; k < P2M_NUM_PWM; k++) {
        const p2m_pwm_t *o = &p2m_pwm[k];
        if (IS_PHASE(o)) continue;                   /* 50 % com fase: PWMVAR_END */
        float d = (p2m_y[o->y_index] - o->vmin) / (o->vmax - o->vmin);
        if (d < 0.0f) d = 0.0f;
        if (d > 1.0f) d = 1.0f;
        uint32_t arr = o->tim->ARR;
        uint32_t top = (o->tim->CR1 & TIM_CR1_CMS) ? arr : arr + 1u;
        *tim_ccr(o->tim, o->ch) = (uint32_t)(d * (float)top + 0.5f);
    }
    PWMVAR_END();                /* fases; libera: tudo entra junto no proximo evento do timer */
    for (int k = 0; k < P2M_NUM_DOUT; k++) {
        const p2m_dout_t *o = &p2m_dout[k];
        o->port->BSRR = (p2m_y[o->y_index] > o->threshold) ? (1u << o->pin)
                                                           : (1u << (o->pin + 16u));
    }
}

/* estado seguro: pinos de PWM viram saida comum em 0 (nada de pino solto na entrada
 * do driver), duties zerados e saidas digitais em 0. Os timers continuam contando. */
static void outputs_off(void)
{
#ifdef P2M_TIM1_BDTR
    TIM1->BDTR &= ~TIM_BDTR_MOE;     /* TIM1: CHx e CHxN no nivel de repouso (0) na hora */
#endif
    for (int k = 0; k < P2M_NUM_PWM; k++) {
        const p2m_pwm_t *o = &p2m_pwm[k];
        pin_low(o->port, o->pin);
        *tim_ccr(o->tim, o->ch) = 0;
    }
#if P2M_NUM_PWMN > 0
    for (int k = 0; k < P2M_NUM_PWMN; k++)
        pin_low(p2m_pwmn[k].port, p2m_pwmn[k].pin);
#endif
    for (int k = 0; k < P2M_NUM_DOUT; k++)
        p2m_dout[k].port->BSRR = 1u << (p2m_dout[k].pin + 16u);
    PWMVAR_OFF();                /* volta a frequencia de partida */
}

/* devolve os pinos aos timers (duty 0 ate a tarefa escrever). Num par complementar,
 * duty 0 = chave de cima desligada e a de baixo ligada o periodo todo. */
static void outputs_on(void)
{
    PHASE_RESET();               /* pernas com fase: todas do zero, em fase, timer parado */
    for (int k = 0; k < P2M_NUM_PWM; k++)
        pin_pwm(&p2m_pwm[k]);
#if P2M_NUM_PWMN > 0
    for (int k = 0; k < P2M_NUM_PWMN; k++)
        pin_pwmn(&p2m_pwmn[k]);
#endif
    PHASE_START();
}

#if P2M_BRK
static int brk_active(void)          /* nivel do pino de break agora */
{
    return (int)((P2M_BRK_PORT->IDR >> P2M_BRK_PIN) & 1u) == P2M_BRK_HIGH;
}
#endif

static void disarm(const char *why)  /* desliga as saidas; pode armar de novo */
{
    uint32_t pm = __get_PRIMASK();
    __disable_irq();
    if (armed) {
        armed = 0;
        outputs_off();
        disarm_reason = why;
    }
    __set_PRIMASK(pm);
}

static void safe_stop(const char *why)   /* falha: saidas desligadas ate reiniciar */
{
    uint32_t pm = __get_PRIMASK();
    __disable_irq();
    if (!stopped) {                      /* guarda o primeiro motivo (a causa) */
        stopped = 1;
        stop_reason = why;
    }
    armed = 0;
    TIM2->CR1 &= ~TIM_CR1_CEN;
    outputs_off();
    __set_PRIMASK(pm);
}

static void arm(int by_host)         /* liga as saidas; os blocos recomecam do inicio */
{
    if (stopped || armed) return;
#if P2M_BRK
    if (brk_active()) {              /* falha externa presente: nao liga nada */
        disarm_reason = "nao armou: a entrada de break (" P2M_BRK_NAME ") esta ativa";
        return;
    }
#endif
    p2m_model_start();               /* a tarefa nao roda os blocos enquanto desarmada */
    __disable_irq();
    if (stopped) { __enable_irq(); return; }   /* erro no inicio de um bloco ou falha agora */
#ifdef P2M_TIM1_BDTR
    TIM1->SR = ~TIM_SR_BIF;          /* break de quando estava desarmada nao conta */
    TIM1->BDTR |= TIM_BDTR_MOE;      /* libera as saidas do TIM1 (os pinos ainda estao em 0) */
    /* A escrita do MOE age no sinal assincrono; a leitura mostra o sinal ja sincronizado,
     * que so chega a 1 alguns ciclos do timer depois (nota do TIMx_BDTR no manual de
     * referencia). Ler na hora dava "nao armou" sem break nenhum: espera ate ~1 us. */
    uint32_t t_moe = DWT->CYCCNT;
    while (!(TIM1->BDTR & TIM_BDTR_MOE) && DWT->CYCCNT - t_moe < P2M_SYSCLK_HZ / 1000000u) { }
    if (!(TIM1->BDTR & TIM_BDTR_MOE)) {        /* continua 0: o break esta ativo e o hardware segura */
        __enable_irq();
        disarm_reason = "nao armou: a entrada de break esta ativa";
        return;
    }
#if P2M_BRK
    TIM1->DIER |= TIM_DIER_BIE;      /* break com a placa armada: para tudo (TIM1_BRK) */
#endif
#endif
    steps = 0;
    p2m_time = 0.0f;
    armed_by_host = by_host;
    t_rx = DWT->CYCCNT;
    disarm_reason = 0;
    outputs_on();
    armed = 1;
    __enable_irq();
}

void p2m_fault(const char *msg)        /* SetErrorMessage() / erro do Coder */
{
    safe_stop(msg);
}

#if P2M_BRK
/* Break com a placa armada: o hardware ja desligou CHx e CHxN do TIM1 (MOE = 0) no instante
 * em que a entrada ficou ativa, mesmo com o programa ocupado ou travado. Aqui o resto
 * (outros timers, saidas digitais) para junto e o painel fica sabendo. Mesma prioridade da
 * tarefa: espera o passo em andamento terminar (nao a interrompe no meio). */
void TIM1_BRK_IRQHandler(void)
{
    TIM1->DIER &= ~TIM_DIER_BIE;     /* o BIF so apaga com a entrada inativa: nao repete */
    if (armed)
        safe_stop("break por hardware: a entrada " P2M_BRK_NAME " ficou ativa (falha do driver "
                  "ou sobrecorrente); saidas do TIM1 desligadas na hora");
}
#endif

/* -------------------------------------------------------- osciloscopio
 * Grava os sinais dos blocos (u... depois y...) num buffer circular a cada
 * `decim` periodos. Com gatilho, guarda `pre` amostras antes do disparo.
 * Quando termina, o laco principal envia tudo pela serial (binario float32).
 */
enum { SC_IDLE, SC_ARMED, SC_POST, SC_DONE };
#ifdef P2M_POINTS
/* Captura fina: guarda todos os pontos que o circuito calculou dentro de cada periodo. Para custar pouco,
 * o periodo entra inteiro no buffer, num bloco: os sinais (uma vez) e depois os que mudam a cada ponto.
 * As linhas so sao montadas na hora de enviar. */
#define FINE_BLOCK  (P2M_SCOPE_CH + P2M_POINTS * P2M_FINE_NF)
#define FINE_BLOCKS ((P2M_SCOPE_N + P2M_POINTS - 1u) / P2M_POINTS + 1u)
#define FINE_SIZE   (FINE_BLOCK * FINE_BLOCKS)
#define SCOPE_SIZE  (FINE_SIZE > P2M_SCOPE_N * P2M_SCOPE_CH ? FINE_SIZE : P2M_SCOPE_N * P2M_SCOPE_CH)
extern float p2m_fine_rec[];                   /* saidas do circuito em cada ponto do periodo */
extern const unsigned char p2m_fine_from[], p2m_fine_ch[];   /* posicao no rec e canal de cada sinal que muda */
static float scope_buf[SCOPE_SIZE];
#else
static float scope_buf[P2M_SCOPE_N * P2M_SCOPE_CH];
#endif
static volatile uint32_t scope_state, scope_force;
static uint32_t scope_decim = 1u, scope_div, scope_w, scope_count, scope_pre, scope_left;
static int32_t scope_trig = -1;
static uint32_t scope_rising = 1u;
static float scope_level, scope_prev;
#ifdef P2M_POINTS
static uint32_t scope_fine;                    /* 1: a captura pedida e a fina */
static uint32_t scope_from;                    /* fina: ponto do buffer onde a captura comeca */
static volatile uint32_t fine_over;            /* a captura fina foi cancelada: nao cabia no periodo */
/* custo de guardar um periodo, em ciclos e com folga (medido na Nucleo). So guarda se terminar antes
 * de 95 % do periodo; senao a captura e cancelada, e o controle continua sem estourar. */
#define FINE_CYC (200u + 14u * P2M_SCOPE_CH + P2M_POINTS * (18u + 4u * P2M_FINE_NF))
#define FINE_LIMIT ((int32_t)((P2M_TASK_ARR + 1u) * (0.95f - (float)FINE_CYC / (P2M_TS * (float)P2M_SYSCLK_HZ))))
#endif

static inline float sig_value(uint32_t k)
{
    return (k < P2M_NUM_UVIS) ? p2m_u[p2m_uvis[k]] : p2m_y[k - P2M_NUM_UVIS];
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

#ifdef P2M_POINTS
/* o gatilho disparou entre as amostras prev e v? */
static inline int scope_cross(float prev, float v)
{
    return scope_rising ? (prev < scope_level && v >= scope_level)
                        : (prev > scope_level && v <= scope_level);
}

__attribute__((optimize("no-tree-loop-distribute-patterns")))   /* o compilador nao pode por memcpy no lugar */
static void scope_period(void)                   /* captura fina: um periodo inteiro */
{
    uint32_t st = scope_state, hit = P2M_POINTS;
    if (st != SC_ARMED && st != SC_POST) return;
    float *b = &scope_buf[scope_w * FINE_BLOCK], *p = b + P2M_SCOPE_CH;
    for (uint32_t k = 0; k < P2M_SCOPE_CH; k++) b[k] = sig_value(k);
    if (!armed) {                               /* desarmada o circuito nao roda: valores parados */
        for (uint32_t n = 0; n < P2M_POINTS; n++)
            for (uint32_t i = 0; i < P2M_FINE_NF; i++) *p++ = b[p2m_fine_ch[i]];
    } else if (P2M_FINE_NF == P2M_FINE_NY) {
        /* de 4 em 4: o memcpy desta biblioteca copia byte a byte e seria varias vezes mais lento */
        typedef struct { float v[4]; } four_t;
        const float *r = p2m_fine_rec;
        uint32_t n = P2M_POINTS * P2M_FINE_NF;
        for (; n >= 4u; n -= 4u, p += 4, r += 4) *(four_t *)p = *(const four_t *)r;
        for (; n; n--) *p++ = *r++;
    } else {
        for (uint32_t n = 0; n < P2M_POINTS; n++)
            for (uint32_t i = 0; i < P2M_FINE_NF; i++) *p++ = p2m_fine_rec[n * P2M_FINE_NY + p2m_fine_from[i]];
    }

    if (st == SC_ARMED) {
        /* primeiro ponto deste periodo que ja tem as amostras de antes do disparo */
        uint32_t first = scope_count >= scope_pre ? 0u : scope_pre - scope_count;
        if (scope_trig < 0 || scope_force) {
            hit = first;
        } else {
            uint32_t i = 0;
            while (i < P2M_FINE_NF && p2m_fine_ch[i] != (uint32_t)scope_trig) i++;
            const float *v = b + P2M_SCOPE_CH + i;
            float prev = scope_prev;
            if (i == P2M_FINE_NF) {             /* sinal que so muda uma vez por periodo */
                if (scope_count && first == 0u && scope_cross(prev, b[scope_trig])) hit = 0u;
                prev = b[scope_trig];
            } else {
                for (uint32_t n = 0; n < P2M_POINTS; n++, v += P2M_FINE_NF) {
                    if (n >= first && (n || scope_count) && scope_cross(prev, *v)) { hit = n; break; }
                    prev = *v;
                }
            }
            scope_prev = prev;
        }
        if (hit < P2M_POINTS) {
            scope_from = (scope_w * P2M_POINTS + hit + FINE_BLOCKS * P2M_POINTS - scope_pre) % (FINE_BLOCKS * P2M_POINTS);
            scope_left = P2M_SCOPE_N - scope_pre + hit;     /* pontos que faltam, contando este periodo */
            st = SC_POST;
        }
        if (scope_count < 0xFFFF0000u) scope_count += P2M_POINTS;
    }
    if (st == SC_POST) {
        if (scope_left <= P2M_POINTS) st = SC_DONE;
        else scope_left -= P2M_POINTS;
    }
    scope_w = (scope_w + 1u == FINE_BLOCKS) ? 0u : scope_w + 1u;
    scope_state = st;
}

static inline void scope_task(uint32_t occ)
{
    if (!scope_fine) {
        scope_sample();
    } else if (P2M_FINE_NF > 0u && (int32_t)occ <= FINE_LIMIT) {
        scope_period();
        occ = TIM2->CNT;                        /* a ocupacao mostrada inclui a captura fina */
        if (occ > occ_cnt_max) occ_cnt_max = occ;
    } else if (scope_state == SC_ARMED || scope_state == SC_POST) {
        scope_state = SC_IDLE;
        fine_over = 1u;
    }
}
#else
#define scope_task(occ) scope_sample()
#endif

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
    PWMIN_READ();

    if (armed) {
        /* protecao: entrada analogica fora do limite desliga tudo antes de calcular */
        for (int k = 0; k < P2M_NUM_AIN; k++) {
            const p2m_ain_t *a = &p2m_ain[k];
            float v = p2m_u[a->u_index];
            if (v < a->lim_lo || v > a->lim_hi) {
                if (!stopped) { stop_sig = a->u_index; stop_val = v; }
                safe_stop("entrada fora do limite de protecao");
                break;
            }
        }
#if P2M_HAS_BUTTON
        if (!((P2M_BUTTON_PORT->IDR >> P2M_BUTTON_PIN) & 1u))   /* apertado = 0 */
            disarm("botao da placa apertado");
#endif
    }
    if (armed) {                      /* desarmada: so le as entradas (painel e osciloscopio) */
        uint32_t c0 = DWT->CYCCNT;
        p2m_model_step();
        uint32_t cyc = DWT->CYCCNT - c0;
        p2m_time = (float)(++steps) * P2M_TS;
        if (armed) {                  /* um bloco pode ter parado tudo (p2m_fault) */
            int bad = bad_output();
            if (bad < 0) {
                outputs_write();
            } else {
                if (!stopped) { stop_ysig = bad; stop_val = p2m_y[bad]; }
                safe_stop("saida de bloco invalida (NaN ou infinito), erro numerico "
                          "como divisao por zero");
            }
        }
        calc_cyc_last = cyc;
        if (cyc > calc_cyc_max) calc_cyc_max = cyc;
    }
    uint32_t occ = TIM2->CNT;
    if (occ > occ_cnt_max) occ_cnt_max = occ;
    task_count++;
    scope_task(occ);

    if (TIM2->SR & TIM_SR_UIF) {
        overruns++;
        occ_cnt_max = P2M_TASK_ARR + 1u;
        if (P2M_ON_OVERRUN_STOP)
#ifdef P2M_POINTS
            safe_stop("estouro de tempo: as contas nao couberam no periodo (use menos pontos por periodo)");
#else
            safe_stop("estouro de tempo: o calculo dos blocos nao coube no periodo");
#endif
    }
    if (!stopped) WDG_KICK();         /* a tarefa esta viva */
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
        pin_low(o->port, o->pin);                     /* desarmada: 0 ate armar */
    }
#if P2M_NUM_PWMN > 0
    for (int k = 0; k < P2M_NUM_PWMN; k++) {          /* CHxN: mesmo canal, saida invertida */
        const p2m_pwmn_t *n = &p2m_pwmn[k];
        n->tim->CCER |= 1u << (4u * (n->ch - 1u) + 2u);   /* CCxNE (polaridade normal) */
        pin_low(n->port, n->pin);
    }
#endif
#if P2M_BRK
    gpio_pull(P2M_BRK_PORT, P2M_BRK_PIN, P2M_BRK_PULL);   /* TIM1_BKIN: entrada (F1 sem AF) */
#endif
#ifdef P2M_TIM1_BDTR
    /* tempo morto, break, repouso em 0 (OSSI) e trava LOCK 2, numa escrita so: depois da
     * primeira escrita o LOCK nao muda mais ate reiniciar. MOE fica 0 ate armar. */
    TIM1->BDTR = P2M_TIM1_BDTR;
#endif
    for (int k = 0; k < P2M_NUM_PWMTIM; k++) {
        TIM_TypeDef *t = p2m_pwmtim[k].tim;
        if (t == TIM1) t->BDTR |= TIM_BDTR_MOE;
        t->EGR = TIM_EGR_UG;
    }
    PHASE_RESET();
#ifdef P2M_TIM1_BDTR
    TIM1->BDTR &= ~TIM_BDTR_MOE;                      /* so o arm() liga */
    TIM1->SR = ~TIM_SR_BIF;
#endif
#if P2M_BRK
    NVIC_SetPriority(TIM1_BRK_IRQn, 0);
    NVIC_EnableIRQ(TIM1_BRK_IRQn);
#endif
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
    /* O UG carrega PSC e ARR, mas com TRGO = update (ou reset) ele tambem dispararia o ADC,
     * ja ligado: uma leitura fora de hora, medida contra o CNT inicial (a "ocupacao maxima"
     * mostrava ~80 % no pico). Com TRGO = enable, o UG nao sai para o ADC. */
    TIM2->CR2 = (1u << TIM_CR2_MMS_Pos);              /* TRGO = enable (timer parado: 0) */
    TIM2->EGR = TIM_EGR_UG;
    TIM2->SR = 0;
    (void)TIM2->SR;                                   /* espera as escritas chegarem ao timer */
    TIM2->CR2 = (2u << TIM_CR2_MMS_Pos);              /* TRGO = update */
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
 *   #T|tarefas|calc_us|calc_max_us|ocup_max_%|estouros|parado|v0,v1,...|armada|motivo
 *   #STOP|motivo                         (parada por falha; so reiniciando)
 *   #SCOPE|N|CH|dt|pre  + N*CH float32 (little endian) + "\n#END\n"
 *   #PARAM|N|nome0,nome1,...|v0,v1,...             parametros ajustaveis
 * Pela serial (USART) e tambem pelo ST-LINK (RTT, canal 0), ao mesmo tempo.
 * PC -> placa (uma letra + numeros, fim de linha '\n'):
 *   I  identificacao (+ #PARAM)     R  zera os maximos
 *   S decim canal nivel borda pre [fina]   arma uma captura (canal -1 = sem gatilho; fina = 1:
 *       guarda todos os pontos do circuito dentro do periodo; se nao couber no tempo, #FINE|0)
 *   F  forca o disparo      X  cancela a captura
 *   P indice valor          muda um parametro ao vivo (responde #PARAM)
 *   A  arma (liga as saidas)    D  desarma    Z  reinicia a placa
 *   H  sinal de vida: armada pelo painel, desarma se ficar 1 s sem receber nada
 */
#define P2M_NUM_SIG (P2M_NUM_UVIS + P2M_NUM_Y)
#define P2M_TELE_SIG (P2M_NUM_SIG < 16 ? P2M_NUM_SIG : 16)

static void send_info(void)
{
    uart_puts("#INFO|" P2M_MODEL_NAME "|" P2M_BOARD_NAME "|");
    uart_putg(P2M_TS);
    uart_putc('|'); uart_putu(P2M_SCOPE_N);
    uart_putc('|'); uart_putu(P2M_SCOPE_CH);
    uart_putc('|'); uart_putu(P2M_NUM_UVIS);
    uart_putc('|');
    for (int i = 0; i < P2M_NUM_UVIS; i++) { if (i) uart_putc(','); uart_puts(p2m_u_names[p2m_uvis[i]]); }
    for (int i = 0; i < P2M_NUM_Y; i++) {
        if (i || P2M_NUM_UVIS) uart_putc(',');
        uart_puts(p2m_y_names[i]);
    }
#ifdef P2M_POINTS
    uart_putc('|'); uart_putu(P2M_POINTS);
#endif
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
    uart_putc('|'); uart_putc(armed ? '1' : '0');
    uart_putc('|'); if (!armed && disarm_reason) uart_puts(disarm_reason);
    uart_putc('\n');
    if (stopped) {
        uart_puts("#STOP|");
        uart_puts(stop_reason ? stop_reason : "?");
        if (stop_sig >= 0) {
            uart_puts(": "); uart_puts(p2m_u_names[stop_sig]);
            uart_puts(" = "); uart_putg(stop_val);
        } else if (stop_ysig >= 0) {
            uart_puts(": "); uart_puts(p2m_y_names[stop_ysig]);
            uart_puts(" = "); uart_putg(stop_val);
        }
        uart_putc('\n');
    }
}

static void scope_send(void)
{
    uart_puts("#SCOPE|"); uart_putu(P2M_SCOPE_N);
    uart_putc('|'); uart_putu(P2M_SCOPE_CH);
#ifdef P2M_POINTS
    uart_putc('|'); uart_putg(P2M_TS * (float)scope_decim / (scope_fine ? (float)P2M_POINTS : 1.0f));
#else
    uart_putc('|'); uart_putg(P2M_TS * (float)scope_decim);
#endif
    uart_putc('|'); uart_putu(scope_pre);
    uart_putc('\n');
#ifdef P2M_POINTS
    if (scope_fine) {
        for (uint32_t i = 0; i < P2M_SCOPE_N; i++) {
            uint32_t at = (scope_from + i) % (FINE_BLOCKS * P2M_POINTS);
            const float *b = &scope_buf[at / P2M_POINTS * FINE_BLOCK];
            float row[P2M_SCOPE_CH];
            for (uint32_t k = 0; k < P2M_SCOPE_CH; k++) row[k] = b[k];
            b += P2M_SCOPE_CH + at % P2M_POINTS * P2M_FINE_NF;
            for (uint32_t k = 0; k < P2M_FINE_NF; k++) row[p2m_fine_ch[k]] = b[k];
            uart_putbytes(row, sizeof row);
        }
        uart_puts("\n#END\n");
        scope_state = SC_IDLE;
        return;
    }
#endif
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
    case 'A': arm(1); break;
    case 'D': disarm("desarmada pelo painel"); break;
    case 'H': break;                           /* sinal de vida (t_rx ja foi atualizado) */
    case 'Z': NVIC_SystemReset(); break;
    case 'R':
        calc_cyc_max = 0; occ_cnt_max = 0;
        break;
    case 'F': scope_force = 1; break;
    case 'X': scope_state = SC_IDLE; break;
    case 'S': {
        long decim = strtol(p, &p, 10);
        long ch    = strtol(p, &p, 10);
        float lvl  = strtof(p, &p);
        long edge  = strtol(p, &p, 10);
        long pre   = strtol(p, &p, 10);
#ifdef P2M_POINTS
        long fine  = strtol(p, &p, 10);         /* 1: todos os pontos do circuito */
#endif
        scope_state = SC_IDLE;
        __DMB();
#ifdef P2M_POINTS
        scope_fine = fine ? 1u : 0u;
        if (fine) decim = 1;                    /* a fina guarda todos os pontos, sempre */
#endif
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

typedef struct { char s[64]; uint32_t n; } rx_line_t;

static void rx_feed(rx_line_t *L, char c)   /* junta bytes em linhas de comando */
{
    t_rx = DWT->CYCCNT;
    if (c == '\n' || c == '\r') {
        if (L->n) { L->s[L->n] = 0; command(L->s); }
        L->n = 0;
    } else if (L->n < sizeof(L->s) - 1u) {
        L->s[L->n++] = c;
    }
}

static void uart_poll_rx(void)
{
    static rx_line_t from_uart, from_rtt;      /* cada origem com sua linha */
    while (rx_tail != rx_head) {
        char c = (char)rx_buf[rx_tail];
        rx_tail = (rx_tail + 1u) % RX_SIZE;
        rx_feed(&from_uart, c);
    }
    int c;
    while ((c = rtt_getc()) >= 0) {
        rtt_host = 1;
        t_rtt = DWT->CYCCNT;
        rx_feed(&from_rtt, (char)c);
    }
}

/* ------------------------------------------------ falha grave do processador
 * Ponteiro invalido, divisao proibida, pilha estourada... no codigo dos blocos.
 * Desliga as saidas na hora e fica parada contando ao painel o que houve (Z
 * reinicia). Se nem isso funcionar, o watchdog reinicia a placa desarmada. */
void HardFault_Handler(void)
{
    __disable_irq();
    TIM2->CR1 &= ~TIM_CR1_CEN;
    outputs_off();
    armed = 0;
    stopped = 1;
    stop_sig = -1;
    stop_ysig = -1;
    stop_reason = "falha grave do processador (HardFault): ponteiro invalido, divisao "
                  "ou pilha estourada no codigo dos blocos";
    uint32_t t = DWT->CYCCNT - P2M_SYSCLK_HZ, t_led = t;
    int led = 0;
    for (;;) {
        WDG_KICK();
#if P2M_UART_ENABLED
        uint32_t sr = P2M_UART->SR;
        if (sr & (USART_SR_RXNE | USART_SR_ORE)) {
            char c = (char)P2M_UART->DR;
            if ((sr & USART_SR_RXNE) && c == 'Z') NVIC_SystemReset();
            if ((sr & USART_SR_RXNE) && c == 'I') send_info();
        }
#endif
        int r = rtt_getc();
        if (r >= 0) { rtt_host = 1; t_rtt = DWT->CYCCNT; }
        if (r == 'Z') NVIC_SystemReset();
        if (r == 'I') send_info();
        if (DWT->CYCCNT - t >= P2M_SYSCLK_HZ / 4u) { t = DWT->CYCCNT; telemetry(); }
        if (DWT->CYCCNT - t_led >= P2M_SYSCLK_HZ / 8u) { t_led = DWT->CYCCNT; led_set(led ^= 1); }
    }
}

/* IWDG: se a tarefa deixar de rodar (travou, interrupcao perdida...), a placa
 * reinicia com as saidas desligadas. Depois de ligado, nao desliga mais. */
static void watchdog_init(void)
{
    IWDG->KR = 0xCCCCu;                       /* liga (e liga o oscilador LSI) */
    IWDG->KR = 0x5555u;                       /* libera PR e RLR */
    IWDG->PR = P2M_WDG_PR;                    /* ~3 periodos da tarefa, no minimo 0,25 s */
    IWDG->RLR = P2M_WDG_RLR;
    for (uint32_t n = 0; IWDG->SR && n < 1000000u; n++) { }
    WDG_KICK();
}

/* --------------------------------------------------------------- main */
int main(void)
{
    SCB->VTOR = FLASH_BASE;                     /* tabela de interrupcoes na flash */
    clock_init();
    rtt_init();
    uart_init();
#if P2M_HAS_LED
    gpio_cfg(P2M_LED_PORT, P2M_LED_PIN, GPIO_OUT_PP);
#endif
    uart_puts("\n[p2m] " P2M_MODEL_NAME " em " P2M_BOARD_NAME "\n");
    send_info();
    send_params();

    if (RCC->CSR & RCC_CSR_IWDGRSTF) {          /* a placa voltou de um travamento */
        stopped = 1;
        stop_reason = "a placa reiniciou pelo watchdog: a tarefa travou ou deixou de rodar";
    }
    RCC->CSR |= RCC_CSR_RMVF;                   /* limpa os motivos de reinicio */
    watchdog_init();

    inputs_init();
    PWMIN_INIT();
    outputs_init();
    task_timer_init();
#if P2M_HAS_BUTTON
    pin_in_pullup(P2M_BUTTON_PORT, P2M_BUTTON_PIN);
#endif
    p2m_model_start();
    if (!stopped) start_all();
    if (P2M_AUTO_ARM) arm(0);

    uint32_t t_last = DWT->CYCCNT, t_led = t_last;
    int led_on = 0;
    for (;;) {
        uart_poll_rx();
        if (rtt_host && DWT->CYCCNT - t_rtt > 2u * P2M_SYSCLK_HZ) rtt_host = 0;
        if (stopped) WDG_KICK();                /* parada: a tarefa nao alimenta mais */
        if (armed && armed_by_host && DWT->CYCCNT - t_rx > P2M_SYSCLK_HZ)
            disarm("o painel parou de responder (cabo solto, PC ou programa fechado)");
        if (scope_state == SC_DONE) scope_send();
#ifdef P2M_POINTS
        if (fine_over) { fine_over = 0; uart_puts("#FINE|0\n"); }   /* nao coube: avisa o painel */
#endif
        if (DWT->CYCCNT - t_last >= P2M_SYSCLK_HZ / 4u) {   /* 4 vezes por segundo */
            t_last = DWT->CYCCNT;
            telemetry();
        }
        /* LED: aceso fixo = armada (saidas ligadas); pisca devagar (1 Hz) = desarmada;
         * pisca rapido (4 Hz) = parada por falha */
        if (armed) {
            led_set(led_on = 1);
        } else if (DWT->CYCCNT - t_led >= (stopped ? P2M_SYSCLK_HZ / 8u : P2M_SYSCLK_HZ / 2u)) {
            t_led = DWT->CYCCNT;
            led_set(led_on ^= 1);
        }
    }
}
