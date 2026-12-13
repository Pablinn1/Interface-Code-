# plecs2mcu

Leva o código de um bloco **C-Script do PLECS** para um microcontrolador STM32,
sem STM32CubeIDE e sem o TSP da Plexim. O motor lê o `.plecs`, gera o firmware
(E/S + tarefa de tempo real), compila e grava a placa.

Fase atual: motor validado + **interface gráfica**, placa **Nucleo-F401RE**.

## Interface

Dê dois cliques em **`Abrir plecs2mcu.bat`** (ou `python interface.py`). Abre uma
janela com três passos:

1. **Modelo** – escolha o `.plecs`; a tela lista os C-Scripts, mostra o código e
   pede o valor dos parâmetros que vêm do workspace do PLECS.
2. **Placa e ligações** – para cada entrada/saída do C-Script escolha a função e
   o pino (só aparecem os pinos que servem). Conflitos e períodos impossíveis
   aparecem na hora.
3. **Gravar** – compila e grava; erros no código do C-Script apontam seção e linha.
4. **Painel ao vivo** – conecta na porta COM do ST-LINK e mostra tempo de cálculo,
   ocupação, estouros e os valores dos sinais. Tem um **osciloscópio**: a placa
   grava até 500 amostras dos sinais do C-Script (até 8 sinais), com gatilho,
   pré-disparo e janela de 50 µs·500 até 50 s; a tela mostra o gráfico, média,
   mínimo, máximo, pico a pico e RMS, e exporta CSV. A porta "Simulador" testa a
   tela sem placa.

O projeto é salvo no mesmo `.json` usado pela linha de comando. A janela é uma
página servida só para o próprio computador (127.0.0.1, com chave de acesso);
o programa fecha sozinho quando a janela é fechada.

## Linha de comando

```powershell
python plecs2mcu.py listar   C:\caminho\modelo.plecs        # mostra os C-Scripts
python plecs2mcu.py compilar exemplos\dobra_tensao_f401.json  # gera e compila
python plecs2mcu.py gravar   exemplos\dobra_tensao_f401.json  # gera, compila e grava
```

Ferramentas usadas (detectadas sozinhas):
- compilador e OpenOCD do TSP STM32 do PLECS (`PLECS_TSP\tsp_stm32\bin`);
- CMSIS do pacote `STM32Cube_FW_F4_*` em `%USERPROFILE%\STM32Cube\Repository`.

Outros caminhos podem ser informados no projeto em `"ferramentas"`
(`gcc_bin`, `openocd_dir`, `cube_f4`).

## Arquivo de projeto

```json
{
  "modelo": "C:/Users/Pablo/Desktop/Testes/Testes.plecs",
  "cscript": "F303/C-Script",
  "placa": "nucleo_f401re",
  "entradas": [
    {"sinal": 0, "funcao": "analogica", "pino": "A0", "escala": 1.0, "offset": 0.0}
  ],
  "saidas": [
    {"sinal": 0, "funcao": "analogica", "pino": "D7", "faixa": [0, 3.3], "freq_pwm": 20000}
  ]
}
```

| Campo | Significado |
|---|---|
| `sinal` | terminal do C-Script (`0`) ou `[terminal, índice]` para sinais vetoriais |
| entrada `analogica` | ADC; o C-Script recebe `tensão_no_pino × escala + offset` (unidades reais) |
| entrada `digital` | 0/1; opções `invertido`, `resistor` (`pull-up`/`pull-down`) |
| saída `analogica` | tensão média por PWM + filtro RC; `faixa` = valores que viram 0 % e 100 % |
| saída `pwm` | duty direto (faixa padrão 0..1), `portadora` `triangular` (padrão) ou `dente` |
| saída `digital` | liga se o valor passar de `limiar` (padrão 0,5) |
| `periodo` | sobrescreve o *Sample time* do C-Script (s) |
| `parametros` | valores dos parâmetros do C-Script que dependem do workspace do PLECS |
| `forcar_float` | troca `double` por `float` (o FPU do Cortex-M4 só faz `float`); padrão `true` |
| `parar_se_estourar` | desliga as saídas se o C-Script não couber no período; padrão `true` |

Pinos aceitam o nome do conector da placa (`A0`, `D7`) ou do MCU (`PA0`, `PA8`).

## Como o firmware funciona (STM32F4)

```
TIM2 (período Ts) ──TRGO──► ADC1, grupo injetado (até 4 entradas analógicas)
   └─ fim de conversão ──► interrupção: entradas → Output() → Update() → saídas
```

- Duties escritos com *preload*: entram no próximo período do PWM, sem glitch.
- O tempo do C-Script é medido com o contador de ciclos (DWT) e a ocupação do
  período com o TIM2. Se o C-Script estourar o período, as saídas vão para o
  estado seguro e a telemetria avisa.
- **Telemetria e osciloscópio**: porta COM virtual do ST-LINK, 115200 baud (protocolo
  descrito em `families/stm32f4/p2m_main.c`). Exemplo de linha de telemetria (4 por segundo):
  `#T|125000|4.00000e-1|5.20000e-1|9.00000e0|0|0|1.23400e0,2.46800e0`
- O LED da placa pisca (se não estiver em uso) para mostrar que o firmware está vivo.

## Macros do C-Script suportadas

`InputSignal`, `OutputSignal`, `Input`, `Output`, `NumInputSignals`,
`NumOutputSignals`, `DiscState`, `CurrentTime`, `SampleTimePeriod`,
`ParamRealData`, `ParamNumElements`, `IsMajorStep` (sempre 1),
`SetErrorMessage` (para o conversor com segurança). Seções: Declarations,
Start, Output, Update, Terminate.

Não suportado (só existe na simulação): estados contínuos, zero-crossings,
`NextSampleHit`, parâmetros de texto.

## Estrutura

```
plecs2mcu.py              linha de comando
interface.py, ui/         interface grafica (servidor local + HTML)
p2m/service.py            funcoes comuns a interface e linha de comando
p2m/plecs_reader.py       leitura do .plecs e extração dos C-Scripts
p2m/generator.py          validação (pinos, timers, período) e geração do código
p2m/toolchain.py          compilação e gravação
boards/*.json             banco de placas
families/stm32f4/         firmware da família (registradores, sem HAL)
runtime/p2m_cscript.h     macros do C-Script reimplementadas
```
