/*
 * p2m_hw.h - tipos das tabelas de E/S geradas para a familia STM32F1 (Cortex-M3).
 */
#ifndef P2M_HW_H
#define P2M_HW_H

#include <stdint.h>
#include "stm32f1xx.h"

typedef struct {            /* entrada analogica (ADC1, grupo injetado) */
    GPIO_TypeDef *port;
    uint8_t pin;
    uint8_t channel;
    uint8_t u_index;        /* posicao em p2m_u[] */
    float scale;            /* unidade real por volt no pino */
    float offset;
    float lim_lo, lim_hi;   /* limites de protecao (fora deles: para tudo) */
} p2m_ain_t;

typedef struct {            /* entrada digital */
    GPIO_TypeDef *port;
    uint8_t pin;
    uint8_t u_index;
    uint8_t invert;
    uint8_t pull;           /* 0 nenhum, 1 pull-up, 2 pull-down */
} p2m_din_t;

#define P2M_PWMIN_NONE 0xFFu
typedef struct {            /* entrada que mede um PWM de fora (o timer inteiro e dela) */
    TIM_TypeDef *tim;
    uint8_t ch;             /* 1 ou 2: canal do pino */
    GPIO_TypeDef *port;
    uint8_t pin;
    uint8_t af;             /* nao usado no F1 */
    uint8_t pull;           /* 0 nenhum, 1 pull-up, 2 pull-down */
    uint8_t invert;         /* 1 = conta o tempo em 0 (ex.: optoacoplador que inverte) */
    uint8_t vary;           /* 1 = a frequencia muda (LLC): usa o ultimo periodo, sem media */
    uint8_t u_duty, u_freq; /* posicoes em p2m_u[]; P2M_PWMIN_NONE = nao usa */
    uint16_t psc;           /* prescaler do timer */
    uint32_t top;           /* fim da contagem: 1,25 periodo na menor frequencia */
    uint32_t step;          /* periodo da tarefa em contagens */
    float clk;              /* contagens por segundo */
} p2m_pwmin_t;

typedef struct {            /* timer usado para PWM */
    TIM_TypeDef *tim;
    uint32_t arr;           /* periodo em contagens - 1 */
    uint8_t center;         /* 1 = portadora triangular */
} p2m_pwmtim_t;

typedef struct {            /* saida PWM (duty ou tensao media via filtro RC) */
    TIM_TypeDef *tim;
    uint8_t ch;             /* 1..4 */
    GPIO_TypeDef *port;
    uint8_t pin;
    uint8_t af;             /* nao usado no F1 (pinos fixos, sem remapeamento) */
    uint8_t y_index;        /* posicao em p2m_y[] */
    float vmin;             /* valor que vira duty 0 */
    float vmax;             /* valor que vira duty 1 */
} p2m_pwm_t;

typedef struct {            /* saida complementar (CHxN) de um PWM do TIM1, com tempo morto */
    TIM_TypeDef *tim;
    uint8_t ch;             /* 1..3: o mesmo canal (e o mesmo duty) da saida principal */
    GPIO_TypeDef *port;
    uint8_t pin;
    uint8_t af;             /* nao usado no F1 */
} p2m_pwmn_t;

typedef struct {            /* timer com a frequencia vinda de uma saida de bloco */
    TIM_TypeDef *tim;
    uint8_t y_index;        /* frequencia em Hz, em p2m_y[] */
    uint8_t sub;            /* ARR = clk / f - sub */
    uint32_t arr0;          /* ARR ao armar (freq_pwm) */
    float clk;              /* contagens por segundo (metade na triangular e na fase) */
    float fmin, fmax;       /* faixa permitida (Hz) */
} p2m_fvar_t;

typedef struct {            /* saida digital */
    GPIO_TypeDef *port;
    uint8_t pin;
    uint8_t y_index;
    float threshold;
} p2m_dout_t;

extern const p2m_ain_t    p2m_ain[];
extern const p2m_din_t    p2m_din[];
extern const p2m_pwmin_t  p2m_pwmin[];
extern const p2m_pwmtim_t p2m_pwmtim[];
extern const p2m_pwm_t    p2m_pwm[];
extern const p2m_pwmn_t   p2m_pwmn[];
extern const p2m_fvar_t   p2m_fvar[];
extern const p2m_dout_t   p2m_dout[];
extern const char * const p2m_u_names[];
extern const uint8_t p2m_uvis[];      /* entradas mostradas no painel (indices de p2m_u) */
extern const char * const p2m_y_names[];

#endif
